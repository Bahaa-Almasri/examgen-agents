"""Render the PPTX and PDF lectures of the sample course from their Markdown sources.

    python scripts/make_sample_files.py            # writes sample_data/db101/lectures/lec-02.pptx and lec-06.pdf
    python scripts/make_sample_files.py --out DIR  # writes them to DIR instead

Two lectures of the synthetic DB101 course ship only as a PowerPoint deck and a PDF, so that ingestion exercises
those loaders. Their text is written in Markdown under ``sample_data/db101/sources/``; edit the Markdown and run
this script again. The output is deterministic: no timestamps, fixed document properties.

The PDF writer is deliberately small: standard Type 1 fonts (Helvetica, Helvetica-Bold, Courier) with
WinAnsiEncoding, A4 pages, text only. Characters outside WinAnsi are replaced with ASCII equivalents.
"""

from __future__ import annotations

import argparse
import io
import re
import textwrap
import zlib
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "sample_data" / "db101"
SOURCES_DIR = SAMPLE_DIR / "sources"
LECTURES_DIR = SAMPLE_DIR / "lectures"

#: Markdown source -> rendered file, inside ``sample_data/db101/``.
TARGETS = (("lec-02.md", "lec-02.pptx"), ("lec-06.md", "lec-06.pdf"))

AUTHOR = "DB101 sample course (synthetic)"
FIXED_TIME = datetime(2025, 9, 1, 9, 0, 0)


# --------------------------------------------------------------------------------------------------
# Markdown subset
# --------------------------------------------------------------------------------------------------


@dataclass
class Block:
    """One block of the Markdown subset used by the sample lectures."""

    kind: str  # "h1", "h2", "p", "li", "code", "table"
    text: str = ""
    marker: str = ""  # list marker: "-" or "1." etc.
    lines: list[str] = field(default_factory=list)  # code lines
    rows: list[list[str]] = field(default_factory=list)  # table rows, header first


_ORDERED = re.compile(r"^(\d+)\.\s+(.*)$")


def _inline(text: str) -> str:
    """Drop inline Markdown emphasis and code marks."""
    return re.sub(r"\*\*|`", "", text).strip()


def parse_markdown(text: str) -> list[Block]:
    """Parse headings, paragraphs, lists, fenced code and pipe tables."""
    blocks: list[Block] = []
    paragraph: list[str] = []
    in_code = False

    def flush() -> None:
        if paragraph:
            blocks.append(Block("p", _inline(" ".join(paragraph))))
            paragraph.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            flush()
            if in_code:
                in_code = False
            else:
                in_code = True
                blocks.append(Block("code"))
            continue
        if in_code:
            blocks[-1].lines.append(line)
            continue
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if line.startswith("# "):
            flush()
            blocks.append(Block("h1", _inline(line[2:])))
        elif line.startswith("## "):
            flush()
            blocks.append(Block("h2", _inline(line[3:])))
        elif stripped.startswith("|"):
            flush()
            cells = [_inline(c) for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                continue  # header rule
            if not blocks or blocks[-1].kind != "table":
                blocks.append(Block("table"))
            blocks[-1].rows.append(cells)
        elif line.startswith("- "):
            flush()
            blocks.append(Block("li", _inline(line[2:]), marker="-"))
        elif _ORDERED.match(line):
            flush()
            number, rest = _ORDERED.match(line).groups()
            blocks.append(Block("li", _inline(rest), marker=f"{number}."))
        elif raw.startswith("  ") and blocks and blocks[-1].kind == "li" and not paragraph:
            blocks[-1].text = f"{blocks[-1].text} {_inline(stripped)}"
        else:
            paragraph.append(stripped)
    flush()
    return blocks


def table_lines(rows: list[list[str]]) -> list[str]:
    """A pipe table as aligned monospaced lines, with a rule under the header."""
    widths = [max(len(row[i]) for row in rows if i < len(row)) for i in range(len(rows[0]))]
    lines = ["   ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    lines.insert(1, "   ".join("-" * w for w in widths))
    return lines


# --------------------------------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------------------------------

# Advance widths (1/1000 em) of Helvetica for ASCII 32..126, from the standard font metrics.
_HELVETICA_WIDTHS = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,  # space .. /
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,  # 0 .. ?
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,  # @ .. O
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,  # P .. _
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,  # ` .. o
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,  # p .. ~
]
_ASCII_FALLBACK = {"→": "->", "←": "<-", "≤": "<=", "≥": ">=", "≠": "<>",
                   "−": "-", " ": " "}

PAGE_W, PAGE_H = 595.28, 841.89
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 64.0, 64.0, 72.0, 72.0
TEXT_W = PAGE_W - MARGIN_L - MARGIN_R

BODY = ("F1", 10.5, 14.5)  # font, size, leading
H1 = ("F2", 18.0, 24.0)
H2 = ("F2", 13.0, 18.0)
CODE = ("F3", 9.0, 11.5)
FOOTER = ("F1", 8.5, 10.0)
BOLD_FACTOR = 1.08  # Helvetica-Bold is slightly wider; headings wrap with this margin
CODE_ADVANCE = 0.6  # Courier advance in em


def _winansi(text: str) -> bytes:
    for char, ascii_text in _ASCII_FALLBACK.items():
        text = text.replace(char, ascii_text)
    return text.encode("cp1252", errors="replace")


def _pdf_string(text: str) -> str:
    out = []
    for byte in _winansi(text):
        if byte in (0x28, 0x29, 0x5C):  # ( ) backslash
            out.append("\\" + chr(byte))
        elif 32 <= byte <= 126:
            out.append(chr(byte))
        else:
            out.append(f"\\{byte:03o}")
    return "(" + "".join(out) + ")"


def _pdf_text_string(text: str) -> str:
    """A string for the document information dictionary (UTF-16BE with a byte order mark)."""
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def _width(text: str, font: str, size: float) -> float:
    if font == "F3":
        return len(text) * CODE_ADVANCE * size
    units = sum(_HELVETICA_WIDTHS[ord(c) - 32] if 32 <= ord(c) <= 126 else 556 for c in text)
    return units * size / 1000 * (BOLD_FACTOR if font == "F2" else 1.0)


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    if font == "F3":
        limit = max(10, int(width / (CODE_ADVANCE * size)))
        return textwrap.wrap(text, limit, drop_whitespace=False, replace_whitespace=False) or [""]
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and _width(candidate, font, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    return lines + [current] if current else lines or [""]


class _PdfLayout:
    def __init__(self) -> None:
        self.pages: list[list[str]] = []
        self.y = 0.0
        self._new_page()

    def _new_page(self) -> None:
        self.pages.append([])
        self.y = PAGE_H - MARGIN_T

    def ensure(self, height: float) -> None:
        if self.y - height < MARGIN_B and self.pages[-1]:
            self._new_page()

    def space(self, points: float) -> None:
        if self.pages[-1]:
            self.y -= points

    def line(self, text: str, style: tuple[str, float, float], x: float = 0.0) -> None:
        font, size, leading = style
        self.ensure(leading)
        self.y -= leading
        self.pages[-1].append(
            f"BT /{font} {size:g} Tf {MARGIN_L + x:.2f} {self.y:.2f} Td {_pdf_string(text)} Tj ET")

    def lines(self, lines: list[str], style: tuple[str, float, float], x: float = 0.0,
              first_x: float | None = None, marker: str = "") -> None:
        for i, text in enumerate(lines):
            if i == 0 and marker:
                self.ensure(style[2])
                self.pages[-1].append(
                    f"BT /{style[0]} {style[1]:g} Tf {MARGIN_L + (first_x or 0):.2f} {self.y - style[2]:.2f} Td "
                    f"{_pdf_string(marker)} Tj ET")
            self.line(text, style, x)


def render_pdf(markdown: str, *, title: str, footer: str) -> bytes:
    """Render the Markdown subset as a text-only A4 PDF."""
    layout = _PdfLayout()
    for block in parse_markdown(markdown):
        if block.kind == "h1":
            layout.lines(_wrap(block.text, H1[0], H1[1], TEXT_W), H1)
            layout.space(6)
        elif block.kind == "h2":
            layout.space(10)
            layout.ensure(H2[2] + 3 * BODY[2])  # keep a heading with the start of its section
            layout.lines(_wrap(block.text, H2[0], H2[1], TEXT_W), H2)
            layout.space(3)
        elif block.kind == "p":
            layout.lines(_wrap(block.text, BODY[0], BODY[1], TEXT_W), BODY)
            layout.space(6)
        elif block.kind == "li":
            indent = 18.0
            marker = "•" if block.marker == "-" else block.marker
            layout.lines(_wrap(block.text, BODY[0], BODY[1], TEXT_W - indent), BODY, x=indent, first_x=4.0,
                         marker=marker)
            layout.space(2)
        elif block.kind in ("code", "table"):
            source = block.lines if block.kind == "code" else table_lines(block.rows)
            wrapped = [part for src in source for part in _wrap(src, CODE[0], CODE[1], TEXT_W - 14)]
            layout.space(2)
            layout.lines(wrapped, CODE, x=14.0)
            layout.space(8)

    total = len(layout.pages)
    for number, ops in enumerate(layout.pages, start=1):
        text = f"{footer} — page {number} of {total}"
        x = PAGE_W - MARGIN_R - _width(text, FOOTER[0], FOOTER[1])
        ops.append(f"BT /{FOOTER[0]} {FOOTER[1]:g} Tf {x:.2f} {MARGIN_B / 2:.2f} Td {_pdf_string(text)} Tj ET")
    return _pdf_document(layout.pages, title=title)


def _pdf_document(pages: list[list[str]], *, title: str) -> bytes:
    fonts = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Courier"}
    objects: list[bytes] = []  # object n is objects[n - 1]

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # filled in below
    pages_id = add(b"")
    font_ids = {name: add(f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>"
                          .encode("ascii")) for name, base in fonts.items()}
    info = add(f"<< /Title {_pdf_text_string(title)} /Author {_pdf_text_string(AUTHOR)} "
               f"/Producer (make_sample_files.py) >>".encode("ascii"))
    resources = "<< /Font << " + " ".join(f"/{n} {i} 0 R" for n, i in font_ids.items()) + " >> >>"
    kids = []
    for ops in pages:
        stream = zlib.compress("\n".join(ops).encode("latin-1"), 9)
        content = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W:g} {PAGE_H:g}] "
                        f"/Resources {resources} /Contents {content} 0 R >>".encode("ascii")))
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] "
                             f"/Count {len(kids)} >>").encode("ascii")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
              % (len(objects) + 1, catalog, info, xref))
    return out.getvalue()


# --------------------------------------------------------------------------------------------------
# PPTX
# --------------------------------------------------------------------------------------------------

SLIDE_CHAR_BUDGET = 750  # body characters per slide before a continuation slide starts


def render_pptx(markdown: str, *, title: str) -> bytes:
    """Render the Markdown subset as a deck: a title slide, then one or more slides per section."""
    from pptx import Presentation
    from pptx.util import Pt

    blocks = parse_markdown(markdown)
    prs = Presentation()
    heading = next((b.text for b in blocks if b.kind == "h1"), title)
    intro = next((b.text for b in blocks if b.kind == "p"), "")

    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = heading
    slide.placeholders[1].text = intro

    sections: list[tuple[str, list[tuple[str, int, bool]]]] = []
    for block in blocks:
        if block.kind == "h2":
            sections.append((block.text, []))
        elif not sections or block.kind == "h1":
            continue
        elif block.kind == "p":
            sections[-1][1].append((block.text, 0, False))
        elif block.kind == "li":
            text = block.text if block.marker == "-" else f"{block.marker} {block.text}"
            sections[-1][1].append((text, 1, False))
        elif block.kind == "code":
            sections[-1][1].extend((line, 1, True) for line in block.lines if line.strip())
        elif block.kind == "table":
            sections[-1][1].extend((line, 1, True) for line in table_lines(block.rows))

    for name, items in sections:
        pages: list[list[tuple[str, int, bool]]] = [[]]
        used = 0
        for item in items:
            if pages[-1] and used + len(item[0]) > SLIDE_CHAR_BUDGET:
                pages.append([])
                used = 0
            pages[-1].append(item)
            used += len(item[0])
        for index, page in enumerate(pages):
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = name if index == 0 else f"{name} (continued)"
            frame = slide.placeholders[1].text_frame
            frame.word_wrap = True
            for i, (text, level, mono) in enumerate(page):
                paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
                paragraph.text = text
                paragraph.level = level
                for run in paragraph.runs:
                    run.font.size = Pt(16 if level == 0 else 14)
                    if mono:
                        run.font.name = "Courier New"

    props = prs.core_properties
    props.title = title
    props.author = AUTHOR
    props.last_modified_by = AUTHOR
    props.subject = "DB101 Introduction to Database Systems"
    props.created = FIXED_TIME
    props.modified = FIXED_TIME
    props.last_printed = FIXED_TIME
    props.revision = 1
    buffer = io.BytesIO()
    prs.save(buffer)
    return _normalize_zip(buffer.getvalue())


def _normalize_zip(data: bytes) -> bytes:
    """Rewrite a zip with fixed entry timestamps, so the same input gives the same bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            entry = zipfile.ZipInfo(info.filename, date_time=FIXED_TIME.timetuple()[:6])
            entry.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(entry, src.read(info.filename))
    return out.getvalue()


# --------------------------------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------------------------------


def render(source: Path, target_name: str) -> bytes:
    markdown = source.read_text(encoding="utf-8")
    title = next((b.text for b in parse_markdown(markdown) if b.kind == "h1"), source.stem)
    if target_name.endswith(".pdf"):
        number = re.search(r"\d+", source.stem)
        footer = f"DB101 Lecture {int(number.group())}" if number else "DB101"
        return render_pdf(markdown, title=title, footer=footer)
    return render_pptx(markdown, title=title)


def build(out_dir: Path = LECTURES_DIR, sources_dir: Path = SOURCES_DIR) -> list[Path]:
    """Render every target into ``out_dir`` and return the written paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for source_name, target_name in TARGETS:
        path = out_dir / target_name
        path.write_bytes(render(sources_dir / source_name, target_name))
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=LECTURES_DIR, help="output folder (default: %(default)s)")
    args = parser.parse_args(argv)
    for path in build(args.out):
        print(f"wrote {path} ({path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
