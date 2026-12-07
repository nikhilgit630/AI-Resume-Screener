"""Turn an uploaded PDF / DOCX / TXT file into plain text."""
import io
import re

from docx import Document
from pypdf import PdfReader


class ExtractionError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    try:
        if name.endswith(".pdf"):
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif name.endswith(".docx"):
            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:  # many resumes use tables for layout
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            text = "\n".join(parts)
        elif name.endswith(".txt"):
            text = data.decode("utf-8", errors="ignore")
        else:
            raise ExtractionError("Unsupported file type. Use PDF, DOCX or TXT.")
    except ExtractionError:
        raise
    except Exception as exc:  # corrupt files, encrypted PDFs, etc.
        raise ExtractionError(f"Could not read file: {exc}") from exc

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 50:
        raise ExtractionError("Very little text found. Is this a scanned image PDF?")
    return text
