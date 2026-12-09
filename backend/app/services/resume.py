import tempfile
from pathlib import Path

from fastapi import HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.services.parser import extract_text

ALLOWED_SUFFIXES = {".pdf", ".docx"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10MB，普通简历远小于此


async def read_resume(
    file: UploadFile | None, resume_text: str | None
) -> str:
    """拿简历文本：给了文件就读文件，没给就用粘的文本。"""
    if file is not None:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(status_code=400, detail="简历仅支持 PDF 或 DOCX 格式")

        data = await file.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="简历文件超过 10MB，请压缩后再上传")

        # parser 只吃路径，所以先落个临时文件，用完立刻删，不留用户的简历
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            text = await run_in_threadpool(extract_text, tmp_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"简历解析失败：{exc}") from exc
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
    elif resume_text and resume_text.strip():
        text = resume_text
    else:
        raise HTTPException(status_code=400, detail="请上传简历文件，或粘贴简历文本")

    if len(text.strip()) < 50:
        raise HTTPException(status_code=400, detail="简历内容过少，无法分析，请检查文件是否为扫描件")
    return text