"""批量跑评测：拿一份简历快照，把 ground_truth.csv 里的 JD 全过一遍，跟人工分对比。

默认 3 并发，整轮一两分钟。结果按「模型 + prompt 指纹 + JD 原文」缓存，重跑只跑变过的；
单条失败不中断，记成 pred=-1 继续往下走。

用法（在 backend 目录下，用项目自己的 .venv）：

    .venv\\Scripts\\python.exe ..\\eval\\run_match_eval.py
    加 --force 忽略缓存重跑，加 --dry-run 只查文件不调 API

换模型（不填就用服务端默认）：

    …… --provider deepseek --model deepseek-flash --api-key sk-xxx
    …… --provider custom --model gpt-4o-mini --api-key sk-xxx --base-url https://api.example.com/v1
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

# 脚本放在 eval/ 下，而 app 包在 backend/ 下：把 backend 加进搜索路径
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.config import LLM_API_KEY, LLM_MODEL
from app.llm_catalog import (
    DEFAULT_PROVIDER,
    PROVIDERS,
    LLMConfig,
    build_config,
    validate_provider,
)
from app.services.match import MATCH_JSON_EXAMPLE, MATCH_TASK, match_resume_and_jd

EVAL_DIR = Path(__file__).resolve().parent
RESULT_DIR = EVAL_DIR / "results"
CACHE_DIR = RESULT_DIR / "cache"
# 评测集分两个目录放：jds/ 是最早那 20 条，jds_extra/ 是后来用 collect_jds.py 导入的
JD_DIRS = (EVAL_DIR / "jds", EVAL_DIR / "jds_extra")
SUBMIT_INTERVAL = 1.5  # 提交间隔：并发 3 时约 3 秒内发起一轮，够温和


def find_jd_file(jd_id: str) -> Path:
    """按编号找 JD 文件，先找 jds/，再找 jds_extra/。

    只认 jds/ 的话，后来导入的 JD 一打完分，脚本就会因为找不到文件直接崩。
    """
    for directory in JD_DIRS:
        path = directory / f"{jd_id}.txt"
        if path.exists():
            return path
    names = "、".join(d.name for d in JD_DIRS)
    raise FileNotFoundError(f"{jd_id}.txt 在 {names} 里都找不到")


def jd_sort_key(jd_id: str) -> tuple[int, int | str]:
    """按编号里的数字排序，别按字符串：那样 "jd_100" 会跑到 "jd_11" 前面。"""
    m = re.fullmatch(r"jd_(\d+)", jd_id)
    return (0, int(m.group(1))) if m else (1, jd_id)


def band(score: int) -> str:
    """分数换档位，跟接口里那个 _band 是一套规则。"""
    if score >= 85:
        return "85-100"
    if score >= 65:
        return "65-84"
    if score >= 40:
        return "40-64"
    return "0-39"


def check_structure(result: dict, resume_text: str, jd_text: str) -> list[str]:
    """查单条输出的结构，还有 evidence 是不是真能在原文里找到。

    返回问题列表，空的就是没问题。
    """
    if "raw" in result:
        return ["JSON 解析失败，落 raw"]

    reqs = result.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        return ["requirements 缺失或为空"]

    problems: list[str] = []
    nos = sorted(req.get("no") for req in reqs if isinstance(req.get("no"), int))
    if len(nos) != len(reqs) or nos != list(range(1, len(nos) + 1)):
        problems.append(f"编号不连续或重复: {nos}")

    for req in reqs:
        no = req.get("no")
        evidence = req.get("evidence", "")
        if req.get("verdict") == "hit" and evidence not in resume_text:
            problems.append(f"hit#{no} evidence 不在简历原文中")
        elif req.get("verdict") == "gap" and evidence not in jd_text:
            problems.append(f"gap#{no} evidence 不在JD原文中")
    return problems


def load_ground_truth() -> dict[str, int]:
    """读人工标注的分数。

    CSV 是 Excel 另存的，编码可能是 gb18030 而不是 UTF-8，两种都试一下。
    匹配分留空的行跳过并提示条数，这样能边标边跑，不用等全标完。
    """
    path = EVAL_DIR / "ground_truth.csv"
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            with open(path, encoding=encoding, newline="") as f:
                rows = list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue

        truth: dict[str, int] = {}
        pending = 0
        for row in rows:
            jd_id = (row.get("jd_id") or "").strip()
            raw = (row.get("匹配分") or "").strip()
            if not jd_id:
                continue
            if not raw:
                pending += 1
                continue
            try:
                truth[jd_id] = int(float(raw))
            except ValueError:
                pending += 1
        if pending:
            print(f"[提示] {pending} 条 JD 还没标分，本轮跳过；标完再跑即可")
        return truth

    raise RuntimeError(f"{path} 编码无法识别（支持 utf-8-sig / gb18030）")


def prompt_fingerprint(model_name: str) -> str:
    """模型名 + prompt 内容指纹；任何一项变了缓存自动失效，避免复用旧结果。"""
    raw = f"{model_name}|{MATCH_TASK}|{MATCH_JSON_EXAMPLE}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def evaluate_one(
    jd_id: str,
    resume_text: str,
    jd_text: str,
    fingerprint: str,
    *,
    cfg,
    force: bool,
    dry_run: bool,
) -> dict:
    """评测单条 JD，有缓存就直接用缓存。"""
    # 缓存键带上 JD 内容哈希：改写 jd_XX.txt 后旧结果自动失效，不会拿旧判定冒充新结果
    jd_hash = hashlib.sha256(jd_text.encode("utf-8")).hexdigest()[:8]
    cache_file = CACHE_DIR / fingerprint / f"{jd_id}_{jd_hash}.json"
    if cache_file.exists() and not force:
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        return {"jd_id": jd_id, "result": cached, "cached": True}
    if dry_run:
        return {"jd_id": jd_id, "result": None, "cached": False}

    result: dict | None = None
    error = ""
    for attempt in range(1, 3):  # 并发下偶发拥堵，单条最多补一次
        try:
            result = match_resume_and_jd(resume_text, jd_text, cfg=cfg)
            break
        except Exception as exc:  # noqa: BLE001 - 单条失败不能中断整批
            error = str(exc)
            if attempt == 1:
                time.sleep(10)
    if result is None:
        return {"jd_id": jd_id, "result": {"__error__": error or "unknown"}, "cached": False}

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return {"jd_id": jd_id, "result": result, "cached": False}


def main() -> None:
    """跑一轮评测：并发调用、查结构、汇总落盘。"""
    arg_parser = argparse.ArgumentParser(description="批量评测简历与 JD 匹配")
    arg_parser.add_argument("--workers", type=int, default=3, help="并发数，默认 3")
    arg_parser.add_argument("--force", action="store_true", help="忽略缓存重跑")
    arg_parser.add_argument("--dry-run", action="store_true", help="只检查文件，不调 API")
    arg_parser.add_argument("--provider", default="", help="模型来源：zhipu/deepseek/moonshot/dashscope/custom")
    arg_parser.add_argument("--model", default="", help="模型名；不填用该来源的第一个")
    arg_parser.add_argument("--api-key", default="", help="用户自己的 key；不填用服务端默认 key")
    arg_parser.add_argument("--base-url", default="", help="接口地址，custom 来源必填")
    args = arg_parser.parse_args()

    # 先建配置：来源/模型/key 有任何问题在这里就报错，不浪费一整轮调用
    if args.api_key:
        cfg = build_config(args.provider, args.model, args.api_key, args.base_url)
    elif args.model:
        # 没给 key 但指定了模型：只允许用平台代付的智谱
        prov = validate_provider(args.provider or DEFAULT_PROVIDER)
        if prov != "zhipu":
            raise SystemExit(f"没有提供 key 时只能跑平台默认的智谱模型，不能跑 {prov}")
        cfg = LLMConfig(
            provider=prov,
            model=args.model,
            api_key=LLM_API_KEY,
            base_url=PROVIDERS[prov]["base_url"],
        )
    else:
        cfg = None  # 全默认：服务端配置的模型 + key

    model_name = cfg.model if cfg else LLM_MODEL

    resume = (EVAL_DIR / "resume_snapshot.txt").read_text(encoding="utf-8")
    truth = load_ground_truth()
    fingerprint = prompt_fingerprint(model_name)
    total = len(truth)
    print(f"模型: {model_name} | prompt 指纹: {fingerprint} | 并发: {args.workers}")

    # 先把文件都找齐再调 API：缺文件就一条都不调，不浪费额度
    jd_texts: dict[str, str] = {}
    missing: list[str] = []
    for jd_id in truth:
        try:
            jd_texts[jd_id] = find_jd_file(jd_id).read_text(encoding="utf-8")
        except FileNotFoundError:
            missing.append(jd_id)
    if missing:
        raise SystemExit(f"标注表里打了分、但找不到对应的 JD 文件：{'、'.join(missing)}")

    rows: list[dict] = []
    started = time.time()

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {}
        for jd_id in truth:
            futures[
                pool.submit(
                    evaluate_one,
                    jd_id,
                    resume,
                    jd_texts[jd_id],
                    fingerprint,
                    cfg=cfg,
                    force=args.force,
                    dry_run=args.dry_run,
                )
            ] = jd_id
            time.sleep(SUBMIT_INTERVAL)

        done = 0
        for future in as_completed(futures):
            jd_id = futures[future]
            done += 1
            try:
                item = future.result()
            except Exception as exc:  # noqa: BLE001 - 兜底，理论上 evaluate_one 已处理
                rows.append(
                    {"jd_id": jd_id, "pred": -1, "truth": truth[jd_id], "档位命中": False,
                     "问题": f"调用失败: {exc}", "cached": False}
                )
                print(f"[{done}/{total}] {jd_id}: 调用失败 -> {exc}")
                continue

            if args.dry_run and item["result"] is None:
                print(f"[{done}/{total}] {jd_id}: dry-run（文件可读）")
                continue

            result = item["result"]
            if "__error__" in result:
                rows.append(
                    {"jd_id": jd_id, "pred": -1, "truth": truth[jd_id], "档位命中": False,
                     "问题": f"调用失败: {result['__error__']}", "cached": False}
                )
                print(f"[{done}/{total}] {jd_id}: 调用失败 -> {result['__error__']}")
                continue

            problems = check_structure(result, resume, jd_texts[jd_id])
            is_parsed = "raw" not in result
            pred = result.get("score", -1) if is_parsed else -1
            band_ok = is_parsed and isinstance(pred, int) and band(pred) == band(truth[jd_id])
            rows.append(
                {"jd_id": jd_id, "pred": pred, "truth": truth[jd_id], "档位命中": band_ok,
                 "问题": "; ".join(problems) or "无", "cached": item["cached"]}
            )
            tag = "（缓存）" if item["cached"] else ""
            print(
                f"[{done}/{total}] {jd_id}: pred={pred} truth={truth[jd_id]} "
                f"档位{'√' if band_ok else '×'}{tag} | {'; '.join(problems) or '结构合规'}"
            )

    if args.dry_run:
        print("\ndry-run 结束：文件齐全，未调用 API。")
        return

    rows.sort(key=lambda row: jd_sort_key(row["jd_id"]))
    valid = [row for row in rows if isinstance(row["pred"], int) and row["pred"] >= 0]
    violation_count = sum(
        len([p for p in row["问题"].split("; ") if "evidence" in p]) for row in rows
    )
    print("\n===== 汇总 =====")
    print(f"模型: {model_name} | prompt 指纹: {fingerprint} | 耗时 {time.time() - started:.0f}s")
    print(f"解析失败/调用异常: {len(rows) - len(valid)} 条")
    print(f"evidence 违规总数: {violation_count} 处")
    if valid:
        mae = sum(abs(row["pred"] - row["truth"]) for row in valid) / len(valid)
        band_rate = sum(bool(row["档位命中"]) for row in valid) / len(valid)
        print(
            f"MAE: {mae:.1f} 分 | 档位命中率: {band_rate:.0%}"
            f"（{sum(bool(r['档位命中']) for r in valid)}/{len(valid)}）"
        )

    RESULT_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    # 只替换路径非法字符：`.` 要保留，否则 glm-5.3 会显示成 glm-5_3
    safe_model = re.sub(r'[\\/:*?"<>|\s]', "_", model_name)
    out = RESULT_DIR / f"match_eval_{safe_model}_{fingerprint}_{stamp}.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["jd_id", "pred", "truth", "档位命中", "问题", "cached"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"结果已保存: {out}")


if __name__ == "__main__":
    main()
