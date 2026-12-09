"""简历文件转纯文本，PDF 和 Word 两种。

只管抽字，不管结构：抽出来的文本后面交给模型去理解。
解析器本身保持简单，好测也好换。

pymupdf 和 python-docx 都在函数里导入：两个加起来要 0.25 秒，
而它们只在真的上传简历时才用得上。
"""

from pathlib import Path


def extract_text(file_path: str | Path) -> str:
    """PDF 或 Word 简历转纯文本。PDF 按页拼，Word 连段落带表格一起取。"""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"{path} 路径不存在")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(path)
    if suffix == ".docx":
        return _extract_docx(path)
    raise ValueError(f"不支持的格式：{suffix}，仅支持 .pdf / .docx")

def _extract_pdf(path: Path) -> str:
    """逐页抽取 PDF 文本。"""
    import pymupdf

    with pymupdf.open(str(path)) as pdf:
        return "\n".join(page.get_text() for page in pdf)

def _extract_docx(path: Path) -> str:
    """抽取 Word 段落 + 表格文本。"""
    from docx import Document

    doc = Document(path)
    lines = [p.text for p in doc.paragraphs if p.text.strip()]
    # 模板简历大量信息在表格里，只取 paragraphs 会漏掉一半内容
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("用法: uv run python app/services/parser.py <简历文件路径>")
        sys.exit(1)
    text = extract_text(sys.argv[1])
    print(text[:1000])
    print(f"\n--- 共 {len(text)} 字符 ---")