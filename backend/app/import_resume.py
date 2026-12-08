import json
from pathlib import Path
import subprocess
import sys

from .document_worker import MAX_UPLOAD
from .evidence import mentions
from .resume_sections import extract_profile
from .matching import COMMON_SKILLS


def parse_resume(filename, contents):
    kind = Path(filename or "").suffix.lower().lstrip(".")
    if kind not in {"pdf", "docx"} or not isinstance(contents, bytes) or not 0 < len(contents) <= MAX_UPLOAD:
        raise ValueError("Upload a PDF or DOCX of up to 5 MiB.")
    try:
        parsed = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("document_worker.py")), kind],
                                input=contents, capture_output=True, check=True, timeout=12)
        text = json.loads(parsed.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise ValueError("Could not safely read this file. Provide a text-based PDF or DOCX of up to 30 pages.") from None
    fallback = [s for s in COMMON_SKILLS if mentions(text, s)]
    profile, warnings = extract_profile(text, fallback)
    return {"text": text, "profile": profile, "suggested_profile": profile,
            "requires_approval": True, "extraction_warnings": warnings}
