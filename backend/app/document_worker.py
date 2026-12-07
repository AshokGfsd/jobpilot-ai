"""Read-only parser subprocess. Never render document content or follow embedded links."""
import io
import json
import sys
from zipfile import ZipFile


MAX_UPLOAD = 5 * 1024 * 1024
MAX_TEXT = 60000


def docx_text(raw):
    from defusedxml.ElementTree import fromstring
    with ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (len(entries) > 1000 or len(names) != len(entries) or
            not {"[Content_Types].xml", "word/document.xml"} <= names or
            any("vbaproject" in name.lower() for name in names) or
            sum(entry.file_size for entry in entries) > 20 * 1024 * 1024):
            raise ValueError("Invalid or oversized DOCX document")
        xml = fromstring(archive.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in xml.iter(ns + "p"))


def pdf_text(raw):
    from pypdf import PdfReader
    if not raw.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header")
    document = PdfReader(io.BytesIO(raw), strict=True)
    if document.is_encrypted or len(document.pages) > 30:
        raise ValueError("Encrypted or oversized PDF")
    out = []
    for page in document.pages:
        out.append(page.extract_text() or "")
        if sum(map(len, out)) > MAX_TEXT:
            raise ValueError("Document is too long")
    return "\n".join(out)


if __name__ == "__main__":
    try:
        if sys.platform.startswith("linux"):
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (384 << 20, 384 << 20))
            resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        raw = sys.stdin.buffer.read(MAX_UPLOAD + 1)
        if not raw or len(raw) > MAX_UPLOAD:
            raise ValueError("Invalid size")
        text = {"pdf": pdf_text, "docx": docx_text}[sys.argv[1]](raw).strip()
        if not text or len(text) > MAX_TEXT:
            raise ValueError("No readable text or document too long")
        sys.stdout.buffer.write(json.dumps(text).encode())
    except Exception:
        sys.exit(2)
