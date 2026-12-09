"""把 eval/results 下的评测结果汇总成一张对比表。

每份 CSV 出自己那套指标（MAE、档位命中率、evidence 违规、结构失败），按模型分组；
同一个模型跑过好几回的，只留最新那份，免得太旧的结果混进来。
用法（在 backend 目录下，用项目自己的 .venv）：

    .venv\\Scripts\\python.exe ..\\eval\\compare_evals.py
    加 --csv 再存一份 CSV，加 --md 再存一份 Markdown
"""

from __future__ import annotations

import argparse
import csv
import re
from dataclasses import dataclass
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
RESULT_DIR = EVAL_DIR / "results"

# 文件名形如 match_eval_glm_5_3_flash_d81ffb8547a7_20261202_1411.csv
NAME_RE = re.compile(r"^match_eval_(?P<model>.+)_(?P<fp>[0-9a-f]{12})_(?P<stamp>\d{8}_\d{4})\.csv$")


@dataclass
class Metrics:
    """一份评测结果的核心指标。"""

    model: str
    fingerprint: str
    stamp: str
    total: int
    valid: int
    mae: float
    band_hits: int
    violations: int
    struct_fail: int

    @property
    def band_rate(self) -> float:
        return self.band_hits / self.valid if self.valid else 0.0

    @property
    def complete(self) -> bool:
        """有效样本是否够全。样本不齐的结果不能和跑满的放一起排名。"""
        return self.total > 0 and self.valid / self.total >= 0.9


def parse_metrics(path: Path) -> Metrics | None:
    """从一份结果 CSV 里把指标算出来。

    文件名不合规范、或者一行有效数据都没有的，返回 None。
    """
    match = NAME_RE.match(path.name)
    if not match:
        return None

    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return None

    preds: list[tuple[int, int]] = []
    band_hits = 0
    violations = 0
    struct_fail = 0
    for row in rows:
        problem = row.get("问题") or ""
        violations += len([p for p in problem.split("; ") if "evidence" in p])
        if "JSON 解析失败" in problem or "requirements 缺失" in problem:
            struct_fail += 1
        try:
            pred, truth = int(row["pred"]), int(row["truth"])
        except (KeyError, TypeError, ValueError):
            continue
        if pred >= 0:
            preds.append((pred, truth))
            if (row.get("档位命中") or "").strip() == "True":
                band_hits += 1

    if not preds:
        return None

    mae = sum(abs(p - t) for p, t in preds) / len(preds)
    return Metrics(
        model=match["model"],
        fingerprint=match["fp"],
        stamp=match["stamp"],
        total=len(rows),
        valid=len(preds),
        mae=mae,
        band_hits=band_hits,
        violations=violations,
        struct_fail=struct_fail,
    )


def latest_per_model(items: list[Metrics]) -> list[Metrics]:
    """同一模型有多份结果时只留时间戳最新的一份。

    排序规则：跑满的先排，内部按档位命中率降序、MAE 升序；
    样本不齐的排最后并单独标注，避免 11/20 的成绩冒充 20/20。
    """
    best: dict[str, Metrics] = {}
    for item in items:
        cur = best.get(item.model)
        if cur is None or item.stamp > cur.stamp:
            best[item.model] = item
    return sorted(
        best.values(),
        key=lambda m: (not m.complete, -m.band_rate, m.mae, m.model),
    )


def render_markdown(items: list[Metrics]) -> str:
    """渲染成可直接贴进文档的 Markdown 表格。

    完整样本按档位命中率降序排列；样本不齐的单列一块，不参与排名。
    """
    full = [m for m in items if m.complete]
    partial = [m for m in items if not m.complete]

    lines = [
        "| 模型 | 档位命中率 | MAE（分） | evidence 违规 | 结构失败 | 有效样本 |",
        "|---|---|---|---|---|---|",
    ]
    for i, item in enumerate(full):
        rate = f"{item.band_rate:.0%}（{item.band_hits}/{item.valid}）"
        model = f"**{item.model}**" if i == 0 else item.model
        lines.append(
            f"| {model} | {rate} | {item.mae:.1f} | {item.violations} | "
            f"{item.struct_fail} | {item.valid}/{item.total} |"
        )
    if partial:
        lines.append("")
        lines.append("样本不齐、不参与排名：")
        lines.append("")
        for item in partial:
            lines.append(
                f"- {item.model}：{item.valid}/{item.total} 条有效"
                f"（档位 {item.band_rate:.0%}，仅作参考）"
            )
    return "\n".join(lines)


def main() -> None:
    """扫描结果目录，打印对比表，可选落盘。"""
    parser = argparse.ArgumentParser(description="横向对比多份评测结果")
    parser.add_argument("--csv", action="store_true", help="额外输出对比 CSV")
    parser.add_argument("--md", action="store_true", help="额外输出 Markdown 文件")
    args = parser.parse_args()

    if not RESULT_DIR.exists():
        raise SystemExit(f"结果目录不存在：{RESULT_DIR}")

    all_items = [m for p in sorted(RESULT_DIR.glob("*.csv")) if (m := parse_metrics(p))]
    if not all_items:
        raise SystemExit("没有找到符合命名规范的评测结果")

    items = latest_per_model(all_items)
    skipped = len(all_items) - len(items)

    print(f"扫描 {len(all_items)} 份结果，{len(items)} 个模型（同模型只取最新）\n")
    header = f"{'模型':<24}{'档位命中':>12}{'MAE':>8}{'违规':>6}{'失败':>6}{'样本':>8}"
    print(header)
    print("-" * 72)
    for item in items:
        mark = "" if item.complete else "  ← 样本不齐，不作排名"
        print(
            f"{item.model:<24}{item.band_rate:>10.0%}  {item.mae:>7.1f}"
            f"{item.violations:>6}{item.struct_fail:>6}"
            f"{f'{item.valid}/{item.total}':>8}{mark}"
        )
    if skipped:
        print(f"\n（已忽略 {skipped} 份同模型旧结果）")

    markdown = render_markdown(items)
    print("\n===== Markdown =====\n")
    print(markdown)

    if args.csv:
        out = RESULT_DIR / "compare_summary.csv"
        with open(out, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["模型", "档位命中率", "档位命中数", "有效样本", "MAE", "evidence违规", "结构失败", "指纹", "时间"])
            for item in items:
                writer.writerow([
                    item.model, f"{item.band_rate:.3f}", item.band_hits, item.valid,
                    f"{item.mae:.2f}", item.violations, item.struct_fail,
                    item.fingerprint, item.stamp,
                ])
        print(f"\n对比 CSV 已保存：{out}")

    if args.md:
        out = RESULT_DIR / "compare_summary.md"
        out.write_text(f"# 模型横评\n\n{markdown}\n", encoding="utf-8")
        print(f"Markdown 已保存：{out}")


if __name__ == "__main__":
    main()
