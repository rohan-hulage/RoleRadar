"""Reads a PDF, DOCX or text resume into numbered lines."""

import re
from contextlib import suppress
from pathlib import Path

from docx import Document
from docx.table import Table
from pypdf import PageObject, PdfReader

from roleradar.models import Resume


class ResumeError(Exception):
    """The resume could not be read."""


def load_resume(path: Path) -> Resume:
    readers = {".pdf": _read_pdf, ".docx": _read_docx, ".txt": _read_text}
    reader = readers.get(path.suffix.lower())
    if reader is None:
        raise ResumeError(f"{path.name}: use a PDF, DOCX or TXT file.")
    if not path.is_file():
        raise ResumeError(f"Resume not found: {path}")
    try:
        raw_lines = reader(path)
    except Exception as error:  # Parsers raise many types on damaged files.
        raise ResumeError(f"{path.name} could not be read: {error}") from error

    lines = [re.sub(r"\s+", " ", line).strip() for line in raw_lines]
    lines = [line for line in lines if line]
    if not lines:
        raise ResumeError(f"{path.name} has no readable text. If it is a scan, export a text PDF.")
    return Resume(name=path.name, lines=lines, links=_links(path))


def _links(path: Path) -> list[str]:
    """Web addresses that the file keeps behind words. A resume without them is still complete."""
    found: list[str] = []
    with suppress(Exception):  # Parsers raise many types on unusual links.
        if path.suffix.lower() == ".docx":
            found = [link.target_ref for link in Document(str(path)).part.rels.values() if link.reltype.endswith("/hyperlink")]
        elif path.suffix.lower() == ".pdf":
            notes = [note.get_object() for page in PdfReader(path).pages for note in page.get("/Annots") or []]
            found = [str(note["/A"]["/URI"]) for note in notes if "/URI" in note.get("/A", {})]
    return [link for link in dict.fromkeys(found) if link.startswith(("http://", "https://"))]


def _read_text(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def _read_docx(path: Path) -> list[str]:
    lines: list[str] = []
    for block in Document(str(path)).iter_inner_content():
        if isinstance(block, Table):
            lines += [" | ".join(cell.text for cell in row.cells) for row in block.rows]
        else:
            lines += block.text.splitlines()
    return lines


def _page_text(page: PageObject) -> str:
    """The page's text. pypdf can join a large name with the small line under it, so those are split here."""
    parts: list[str] = []
    last: tuple[float, float] | None = None  # Height on the page and font size of the text before.

    def add(text: str, page_matrix: list[float], text_matrix: list[float], _font: object, size: float) -> None:
        nonlocal last
        if text.strip():
            height = text_matrix[4] * page_matrix[1] + text_matrix[5] * page_matrix[3] + page_matrix[5]
            joined = not "".join(parts[-2:]).endswith("\n") and not text.startswith("\n")
            if last and joined and abs(height - last[0]) > min(size, last[1]) / 2:
                parts.append("\n")
            last = height, size
        parts.append(text)

    page.extract_text(visitor_text=add)
    return "".join(parts)


def _read_pdf(path: Path) -> list[str]:
    lines: list[str] = []
    for page in PdfReader(path).pages:
        for line in _page_text(page).splitlines():
            # PDFs break long sentences. Rejoin a line that clearly continues the last one.
            if lines and line[:1].islower() and not lines[-1].rstrip().endswith((".", ":")):
                lines[-1] = f"{lines[-1].rstrip()} {line}"
            else:
                lines.append(line)
    return lines
