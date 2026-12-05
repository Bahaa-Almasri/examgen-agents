"""Text extraction from uploaded lecture files: PDF, DOCX, PPTX, Markdown and plain text.

Written by hand (not LangChain loaders) so page and slide locations are exact.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from examgen.ports import IngestError


@dataclass(frozen=True)
class TextRecord:
    """A unit of text with one location; chunks never cross records."""

    location: str | None       # "p. 3" (PDF page), "slide 7" (PPTX), the section heading (DOCX), None (MD/TXT)
    text: str


@dataclass(frozen=True)
class LoadedDocument:
    page_count: int                                              # PDF pages, PPTX slides; 1 for DOCX/MD/TXT
    records: list[TextRecord] = field(default_factory=list)      # only records with text, in reading order


def load_document(filename: str, data: bytes) -> LoadedDocument:
    """Extract normalized text with page, slide, or heading locations where available."""
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    try:
        if suffix in {"md", "txt"}:
            text = data.decode("utf-8-sig")
            normalized = _normalize(text)
            return LoadedDocument(1, [TextRecord(None, normalized)] if normalized else [])

        if suffix == "pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            records = []
            for number, page in enumerate(reader.pages, start=1):
                text = _normalize(page.extract_text() or "")
                if text:
                    records.append(TextRecord(f"p. {number}", text))
            return LoadedDocument(len(reader.pages), records)

        if suffix == "pptx":
            from pptx import Presentation

            presentation = Presentation(io.BytesIO(data))
            records = []
            for number, slide in enumerate(presentation.slides, start=1):
                parts = [shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False)
                         and shape.text]
                if slide.has_notes_slide:
                    notes = slide.notes_slide.notes_text_frame.text
                    if notes:
                        parts.append(notes)
                text = _normalize("\n".join(parts))
                if text:
                    records.append(TextRecord(f"slide {number}", text))
            return LoadedDocument(len(presentation.slides), records)

        if suffix == "docx":
            from docx import Document as DocxDocument
            from docx.oxml.table import CT_Tbl
            from docx.oxml.text.paragraph import CT_P
            from docx.text.paragraph import Paragraph
            from docx.table import Table

            document = DocxDocument(io.BytesIO(data))
            records: list[TextRecord] = []
            heading: str | None = None
            section: list[str] = []

            def flush() -> None:
                text = _normalize("\n".join(section))
                if text:
                    records.append(TextRecord(heading, text))

            for child in document.element.body.iterchildren():
                if isinstance(child, CT_P):
                    paragraph = Paragraph(child, document)
                    text = paragraph.text
                    if paragraph.style and paragraph.style.name.lower().startswith("heading") and text.strip():
                        flush()
                        heading = text
                        section = [text]
                    elif text:
                        section.append(text)
                elif isinstance(child, CT_Tbl):
                    table = Table(child, document)
                    for row in table.rows:
                        section.append("\t".join(cell.text for cell in row.cells))
            flush()
            return LoadedDocument(1, records)

        raise IngestError("Unsupported document type.")
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError("Could not read the document.") from exc


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
