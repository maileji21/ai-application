"""新加了 JD 之后，把标注表里的空行补齐，人只管填分。

collect_jds.py 只会把 JD 落成文件，可评测要求每条 JD 在 CSV 里都有人打分。
手动往 Excel 里加行容易漏，也容易把编号写错，索性让脚本按文件名补，
补完你只填「匹配分」这一列就行。

用法（在 eval/ 目录下）：

    ..\\backend\\.venv\\Scripts\\python.exe make_ground_truth.py

已有的行原样不动（分数、备注都保留），缺的按编号插进去，岗位名从首行「岗位：」里取，
最后告诉你还剩几条没标。
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
GT = EVAL_DIR / "ground_truth.csv"

# 可能放 JD 的目录：原来的 jds，加上后来攒的 jds_extra
JD_DIRS = [EVAL_DIR / "jds", EVAL_DIR / "jds_extra"]

COLUMNS = ["jd_id", "岗位名", "必备要求", "匹配分", "主要缺口", "备注"]


def read_gt() -> tuple[list[dict], str]:
    """读现有的标注表，顺便把编码带回来，写回去时保持一致。"""
    if not GT.exists():
        return [], "gb18030"
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            with open(GT, encoding=encoding, newline="") as f:
                return list(csv.DictReader(f)), encoding
        except UnicodeDecodeError:
            continue
    raise RuntimeError(f"{GT} 编码无法识别")


def jd_files() -> list[Path]:
    """收集所有 JD 文件，按文件名排序（保证编号顺序稳定）。"""
    files: list[Path] = []
    for d in JD_DIRS:
        if d.is_dir():
            files.extend(sorted(d.glob("jd_*.txt")))
    return files


def job_title(jd_text: str) -> str:
    """从 JD 首行抠岗位名。常见写法是「岗位：xxx」，抠不出来就留空。"""
    for line in jd_text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(?:岗位|职位名称|职位)\s*[:：]\s*(.+)$", line)
        title = m.group(1) if m else line
        return title.strip()[:40]
    return ""


def main() -> int:
    rows, encoding = read_gt()
    known = {(r.get("jd_id") or "").strip() for r in rows}
    files = jd_files()

    if not files:
        print(f"{EVAL_DIR} 下没找到 jd_*.txt，先用 collect_jds.py 导入")
        return 1

    added = 0
    for f in files:
        jd_id = f.stem
        if jd_id in known:
            continue
        rows.append({
            "jd_id": jd_id,
            "岗位名": job_title(f.read_text(encoding="utf-8", errors="ignore")),
            "必备要求": "",
            "匹配分": "",
            "主要缺口": "",
            "备注": "",
        })
        known.add(jd_id)
        added += 1

    # 按编号的**数字**排序，不是按字符串：
    # "jd_021" 字符串比较会排到 "jd_03" 前面，对着 Excel 填分数很容易看错行。
    def sort_key(row: dict) -> tuple[int, int | str]:
        m = re.match(r"jd_(\d+)$", row["jd_id"])
        return (0, int(m.group(1))) if m else (1, row["jd_id"])

    rows.sort(key=sort_key)

    with open(GT, "w", encoding=encoding, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    done = sum(1 for r in rows if (r.get("匹配分") or "").strip())
    pending = [r["jd_id"] for r in rows if not (r.get("匹配分") or "").strip()]

    print(f"JD 文件 {len(files)} 条 | 标注表 {len(rows)} 行 | 本次新增 {added} 行")
    print(f"已打分 {done} 条，待标注 {len(pending)} 条")
    if pending:
        print("待标注：" + "、".join(pending[:12]) + (" …" if len(pending) > 12 else ""))
        print(f"用 Excel 打开 {GT.name}，只填「匹配分」列（0-100 整数）就行")
    else:
        print("全部标完，可以跑 run_match_eval.py 了")
    return 0


if __name__ == "__main__":
    sys.exit(main())
