"""从标注表反向生成 jds/jd_XX.txt，让 JD 文件和表一一对上。

jd_01~08 当初存的是完整原文，后来补的那些只有 CSV 里的「必备要求」摘要，
所以默认只补缺失的文件和缺的标题行，绝不覆盖已有正文，不然内容就丢了。
真要用 CSV 正文整个重写，加 --overwrite，慎用。

只写 JD 原文，不写匹配分、缺口、备注这些标注，免得真值漏进 prompt。

用法：
    python eval/sync_jds.py            补缺失的文件、补岗位标题
    python eval/sync_jds.py --dry-run  只看会做什么，不落盘
    python eval/sync_jds.py --overwrite
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
TRUTH_PATH = EVAL_DIR / "ground_truth.csv"
JD_DIR = EVAL_DIR / "jds"

# Excel 导出/复制粘贴偶尔会把字母 k 弄成“千/月”（Flas千/月 → Flask），已知脏数据就地修正
MOJIBAKE_FIXES = {
    "Flas千/月": "Flask",
    "Doc千/月er": "Docker",
    "千/月ubernetes": "Kubernetes",
}


def read_ground_truth() -> list[dict[str, str]]:
    """读标注表，编码自动认；两种都试不出来就报错，别硬读。"""
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            with open(TRUTH_PATH, encoding=encoding, newline="") as f:
                rows = list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
        print(f"读取 {TRUTH_PATH.name}：{len(rows)} 条，编码 {encoding}")
        return rows
    raise RuntimeError(f"{TRUTH_PATH} 无法用 utf-8-sig / gb18030 解码，请另存为 UTF-8")


def clean_text(raw: str) -> str:
    """清一下 JD 正文：统一换行、修掉已知乱码、去掉孤零零的引号。"""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    for bad, good in MOJIBAKE_FIXES.items():
        text = text.replace(bad, good)
    # 字段被引号包裹时偶尔残留一个孤立结尾引号（jd_09 出现过）
    if text.count('"') % 2 == 1 and text.endswith('"'):
        text = text[:-1].rstrip()
    return text


def build_content(title: str, body: str) -> str:
    """拼出要写盘的内容：岗位标题、空一行、然后正文。"""
    title = title.strip()
    return f"岗位：{title}\n\n{body}\n" if title else f"{body}\n"


def main() -> None:
    """把标注表从头过一遍：缺文件的补上，缺标题的补标题。"""
    parser = argparse.ArgumentParser(description="从 ground_truth.csv 同步 JD 文本文件")
    parser.add_argument("--overwrite", action="store_true", help="用 CSV 正文重写已有文件（会丢原文细节）")
    parser.add_argument("--dry-run", action="store_true", help="只打印动作，不写文件")
    args = parser.parse_args()

    rows = read_ground_truth()
    JD_DIR.mkdir(parents=True, exist_ok=True)

    created, titled, overwritten, skipped = [], [], [], []
    for row in rows:
        jd_id = (row.get("jd_id") or "").strip()
        title = (row.get("岗位名") or "").replace("\n", " ")
        body = clean_text(row.get("必备要求") or "")
        if not jd_id or not body:
            skipped.append(f"{jd_id or '<无编号>'}: 缺 jd_id 或必备要求")
            continue

        path = JD_DIR / f"{jd_id}.txt"
        content = build_content(title, body)

        if not path.exists():
            created.append(jd_id)
            if not args.dry_run:
                path.write_text(content, encoding="utf-8", newline="\n")
            continue

        if args.overwrite:
            overwritten.append(jd_id)
            if not args.dry_run:
                path.write_text(content, encoding="utf-8", newline="\n")
            continue

        # 已有文件：只保证首行有“岗位：xxx”，正文一个字不动
        existing = path.read_text(encoding="utf-8")
        if title and not existing.lstrip().startswith("岗位："):
            titled.append(jd_id)
            if not args.dry_run:
                path.write_text(f"岗位：{title.strip()}\n\n{existing.lstrip()}", encoding="utf-8", newline="\n")
        else:
            skipped.append(f"{jd_id}: 已存在")

    print(f"\n新建 {len(created)} 条：{', '.join(created) or '无'}")
    print(f"补标题 {len(titled)} 条：{', '.join(titled) or '无'}")
    if overwritten:
        print(f"覆盖 {len(overwritten)} 条：{', '.join(overwritten)}")
    print(f"跳过 {len(skipped)} 条：{'; '.join(skipped) or '无'}")
    if args.dry_run:
        print("\n--dry-run：以上动作未落盘")


if __name__ == "__main__":
    main()
