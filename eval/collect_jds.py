"""把粘贴来的 JD 整理成一条条文件，攒评测集用。

招聘站要么 WAF 拦爬（403），要么列表纯 JS 渲染，要么搜索要 CSRF 头，
脚本抓不干净，也不太合规。所以人负责复制、机器负责整理：
复制一条 JD 就几秒钟，切分、去重、编号、统计这些交给脚本。

用法（在 eval/ 目录下）：

    # 新建一个文本文件，每条 JD 之间隔一行 ===
    ..\\backend\\.venv\\Scripts\\python.exe collect_jds.py --src my_jds.txt
    # 也可以指一个目录，里面的 .txt 全部当单条 JD 导进来
    ..\\backend\\.venv\\Scripts\\python.exe collect_jds.py --src D:\\jd_folder

分隔符按这个顺序试，哪个能切出来用哪个：单独一行的 === / ---- / ###，
或者以「岗位：」「职位名称：」开头的行。

不满 80 字的丢掉（多半是复制断了），重复的也丢。
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_OUT = EVAL_DIR / "jds_extra"

# 一条 JD 至少要有这么多字，否则多半只复制到标题
MIN_CHARS = 80

# 分隔符，从上往下试，先匹配到的优先
_SEPARATORS = (
    re.compile(r"^\s*={3,}\s*$", re.MULTILINE),
    re.compile(r"^\s*-{3,}\s*$", re.MULTILINE),
    re.compile(r"^\s*#{3,}\s*$", re.MULTILINE),
    re.compile(r"^\s*(?:岗位|职位名称|职位)[:：]", re.MULTILINE),
)


def split_jds(text: str) -> list[str]:
    """把一大段文本切成多条 JD。切不动就整段当一条。"""
    for pattern in _SEPARATORS:
        parts = [p.strip() for p in pattern.split(text)]
        # 切出来至少两段才算这个分隔符可用，否则换下一种
        if len(parts) >= 2:
            return [p for p in parts if p]
    return [text.strip()] if text.strip() else []


def fingerprint(jd: str) -> str:
    """用前 120 字（去掉空白）算个摘要，拿来去重。"""
    head = re.sub(r"\s+", "", jd)[:120]
    return hashlib.md5(head.encode("utf-8")).hexdigest()


def clean(jd: str) -> str:
    """清掉复制时带进来的杂质：连续空行压成一个，行首尾空格剪掉。"""
    lines = [line.strip() for line in jd.splitlines()]
    out: list[str] = []
    for line in lines:
        if not line and out and not out[-1]:
            continue  # 连续空行只留一个
        out.append(line)
    return "\n".join(out).strip()


def next_number(*directories: Path) -> int:
    """下一个能用的编号：这几个目录里最大的编号加一。"""
    top = 0
    for directory in directories:
        for path in directory.glob("jd_*.txt"):
            m = re.fullmatch(r"jd_(\d+)", path.stem)
            if m:
                top = max(top, int(m.group(1)))
    return top + 1


def load_source(src: Path) -> list[str]:
    """从文件或目录里读出所有候选 JD。"""
    if src.is_dir():
        chunks: list[str] = []
        for f in sorted(src.glob("*.txt")) + sorted(src.glob("*.md")):
            chunks.extend(split_jds(f.read_text(encoding="utf-8", errors="ignore")))
        return chunks
    return split_jds(src.read_text(encoding="utf-8", errors="ignore"))


def main() -> int:
    parser = argparse.ArgumentParser(description="把粘贴的 JD 整理成评测集")
    parser.add_argument("--src", required=True, type=Path, help="JD 文本文件，或装着 txt 的目录")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"输出目录，默认 {DEFAULT_OUT}")
    parser.add_argument("--min-chars", type=int, default=MIN_CHARS, help="单条最少字数，默认 80")
    args = parser.parse_args()

    if not args.src.exists():
        print(f"找不到 {args.src}")
        return 1

    raw = load_source(args.src)
    print(f"切出 {len(raw)} 段")

    seen: set[str] = set()
    kept: list[str] = []
    too_short = 0
    dup = 0

    for jd in raw:
        jd = clean(jd)
        if len(jd) < args.min_chars:
            too_short += 1
            continue
        fp = fingerprint(jd)
        if fp in seen:
            dup += 1
            continue
        seen.add(fp)
        kept.append(jd)

    args.out.mkdir(parents=True, exist_ok=True)
    # 接着已有编号往后排。jds/ 里那 20 条也要数进来：
    # 只看输出目录的话，第一次导入又从 jd_01 开始，和原来的编号撞车。
    start = next_number(EVAL_DIR / "jds", args.out)

    # 位数和已有的 jd_01~jd_20 保持一致；超过 99 条自然变成 3 位，不影响排序
    for i, jd in enumerate(kept, start=start):
        (args.out / f"jd_{i:02d}.txt").write_text(jd, encoding="utf-8")

    avg = sum(len(j) for j in kept) / len(kept) if kept else 0
    print(f"写入 {len(kept)} 条 → {args.out}（编号从 jd_{start:02d} 起）")
    print(f"丢掉：太短 {too_short} 条、重复 {dup} 条")
    print(f"平均长度 {avg:.0f} 字")
    if len(kept) < 20:
        print("提示：少于 20 条时评测结论不稳，建议再攒一些")
    return 0


if __name__ == "__main__":
    sys.exit(main())
