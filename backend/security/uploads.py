"""Limits for uploaded files before application parsing."""
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from fastapi import UploadFile

from core.errors import ApiError


async def read_limited(upload: UploadFile, limit: int) -> bytes:
    chunks = []
    total = 0
    while True:
        chunk = await upload.read(min(1024 * 1024, limit + 1 - total))
        if not chunk:
            return b''.join(chunks)
        total += len(chunk)
        if total > limit:
            raise ApiError(413, '文件超过允许大小')
        chunks.append(chunk)


def validate_office_archive(filename: str, content: bytes) -> None:
    suffix = filename.lower().rsplit('.', 1)[-1]
    if suffix not in {'docx', 'xlsx'}:
        return
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 5000 or sum(entry.file_size for entry in entries) > 200 * 1024 * 1024:
                raise ApiError(400, '文件解压后过大，请拆分后重试')
            names = {entry.filename for entry in entries}
            required = 'word/document.xml' if suffix == 'docx' else 'xl/workbook.xml'
            if '[Content_Types].xml' not in names or required not in names:
                raise ApiError(400, 'Office 文件结构不完整')
    except BadZipFile:
        raise ApiError(400, 'Office 文件格式无效') from None
