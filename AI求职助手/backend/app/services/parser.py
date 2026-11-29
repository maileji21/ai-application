"""
简历文档解析：PDF / Word → 纯文本。

只做文本抽取，不做结构化——结构化交给 llm.structured_chat。
分层的好处：解析器稳定可测，抽取逻辑可独立迭代。
"""
from pathlib import Path
import pymupdf
from docx import Document

def extract_text(file_path: str | Path) -> str:
    """从 PDF / Word 简历中抽取纯文本。

    Args:
        file_path: 简历文件路径，支持 .pdf / .docx

    Returns:
        抽取出的纯文本；PDF 按页拼接，Word 按段落 + 表格拼接

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 不支持的文件格式
    """
    path = Path(file_path)
    if not path.exists():
        raise f"{path}路径不存在"

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(path)
    if suffix == ".docx":
        return _extract_docx(path)
    raise ValueError(f"不支持的格式：{suffix}，仅支持 .pdf / .docx")

def _extract_pdf(path: Path) -> str:
    """逐页抽取 PDF 文本。"""
    with pymupdf.open(str(path)) as pdf:
        return "\n".join(page.get_text() for page in pdf)

def _extract_docx(path: Path) -> str:
    """抽取 Word 段落 + 表格文本。"""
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