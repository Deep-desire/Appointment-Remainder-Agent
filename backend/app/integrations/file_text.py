"""Plain text out of an uploaded Word, PDF, Excel or text file."""

from io import BytesIO
from pathlib import PurePath

from docx import Document as WordFile
from openpyxl import load_workbook
from pypdf import PdfReader

MAX_FILE_BYTES = 5_000_000


class UnreadableFile(ValueError):
    pass


def extract_text(name: str, data: bytes) -> str:
    kind = PurePath(name).suffix.lower()
    if len(data) > MAX_FILE_BYTES:
        raise UnreadableFile("The file is larger than 5 MB.")
    try:
        if kind in (".txt", ".md"):
            text = data.decode("utf-8-sig")
        elif kind == ".docx":
            text = "\n\n".join(p.text for p in WordFile(BytesIO(data)).paragraphs)
        elif kind == ".pdf":
            text = "\n\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)
        elif kind == ".xlsx":
            book = load_workbook(BytesIO(data), read_only=True, data_only=True)
            rows = (row for sheet in book for row in sheet.iter_rows(values_only=True))
            text = "\n\n".join(" ".join(str(c) for c in row if c is not None) for row in rows)
        else:
            raise UnreadableFile("Use a Word (.docx), PDF, Excel (.xlsx) or text file.")
    except UnreadableFile:
        raise
    except Exception as error:  # these libraries raise many kinds of error on a bad file
        raise UnreadableFile("The file could not be read.") from error
    if not text.strip():
        raise UnreadableFile("No text was found in the file.")
    return text
