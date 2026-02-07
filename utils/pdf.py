from pathlib import Path
from typing import Tuple

from pypdf import PdfReader


def extract_text_from_pdf(path: Path, max_pages: int | None = None) -> Tuple[str, int]:
    """Extract text from a PDF using pypdf.

    Returns (text, pages_extracted).
    On failure, returns ("", 0) but does not raise.
    """
    try:
        reader = PdfReader(str(path))
    except Exception:
        return "", 0

    texts: list[str] = []
    pages_extracted = 0
    for i, page in enumerate(reader.pages):
        if max_pages is not None and i >= max_pages:
            break
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        if t.strip():
            texts.append(t)
            pages_extracted += 1

    return "\n\n".join(texts), pages_extracted
