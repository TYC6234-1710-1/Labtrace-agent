import hashlib
import io
import re
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree

MAX_BYTES = 5 * 1024 * 1024
WORD_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DATE_LINE = re.compile(r"^\s*(?:#{1,6}\s+|日期\s*[:：]\s*)?(\d{4}-\d{2}-\d{2})(?:\s|$)")


def read_document(filename: str, body: bytes) -> tuple[str, str, list[tuple[int, str, str | None]]]:
    name = Path(filename.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if not body or len(body) > MAX_BYTES:
        raise ValueError("请选择 5 MB 以内的非空资料。")
    if suffix in {".txt", ".md", ".markdown"}:
        try:
            lines = body.decode("utf-8-sig").splitlines()
        except UnicodeDecodeError as exc:
            raise ValueError("文本资料需要使用 UTF-8 编码。") from exc
    elif suffix == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                entry = archive.getinfo("word/document.xml")
                if entry.file_size > 3 * MAX_BYTES:
                    raise ValueError("Word 正文超过大小限制。")
                contents = archive.read(entry)
            if re.search(br"<!\s*(?:DOCTYPE|ENTITY)", contents.replace(b"\0", b""), re.IGNORECASE):
                raise ValueError("Word 正文包含不受支持的 XML 声明。")
            root = ElementTree.fromstring(contents)
        except (KeyError, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, NotImplementedError) as exc:
            raise ValueError("无法读取 Word 正文。") from exc
        lines = [
            "".join(node.text or "" for node in paragraph.iter(WORD_NAMESPACE + "t"))
            for paragraph in root.iter(WORD_NAMESPACE + "p")
        ]
    else:
        raise ValueError("支持 Markdown、TXT 和 DOCX。")

    passages = []
    current_date = None
    for position, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        match = DATE_LINE.match(line)
        if match:
            try:
                current_date = date.fromisoformat(match[1]).isoformat()
            except ValueError:
                pass
        passages.extend((position, line[start:start + 900], current_date) for start in range(0, len(line), 900))
        if len(passages) > 5000:
            raise ValueError("单份资料最多支持 5,000 个文本片段。")
    if not passages:
        raise ValueError("资料中没有可索引的正文。")
    return name, hashlib.sha256(body).hexdigest(), passages
