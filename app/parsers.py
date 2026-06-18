from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


class ParseError(ValueError):
    pass


TEXT_SUFFIXES = {".txt", ".md", ".tex"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | {".pdf", ".ppt", ".pptx"}


def parse_file(path: Path) -> list[tuple[str, str]]:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ParseError(f"Unsupported file type: {suffix}")
    if suffix in TEXT_SUFFIXES:
        return parse_text(path)
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".pptx":
        return parse_pptx(path)
    if suffix == ".ppt":
        return parse_ppt(path)
    raise ParseError(f"Unsupported file type: {suffix}")


def parse_text(path: Path) -> list[tuple[str, str]]:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return [("text", path.read_text(encoding=encoding))]
        except UnicodeDecodeError:
            continue
    raise ParseError("Could not decode text file")


def parse_pdf(path: Path) -> list[tuple[str, str]]:
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.txt"
            result = subprocess.run(
                [pdftotext, "-layout", str(path), str(out_path)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0 and out_path.exists():
                text = out_path.read_text(encoding="utf-8", errors="ignore")
                if text.strip():
                    return split_pdf_pages(text)
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover - dependency guard
        raise ParseError("PDF parsing requires pdftotext or pypdf") from exc
    reader = PdfReader(str(path))
    pages = []
    for index, page in enumerate(reader.pages, start=1):
        pages.append((f"page {index}", page.extract_text() or ""))
    return pages


def split_pdf_pages(text: str) -> list[tuple[str, str]]:
    raw_pages = text.split("\f")
    pages = []
    for index, page_text in enumerate(raw_pages, start=1):
        if page_text.strip():
            pages.append((f"page {index}", page_text))
    return pages or [("document", text)]


def parse_pptx(path: Path) -> list[tuple[str, str]]:
    try:
        from pptx import Presentation
    except Exception as exc:  # pragma: no cover - dependency guard
        raise ParseError("PPTX parsing requires python-pptx") from exc
    presentation = Presentation(str(path))
    slides = []
    for index, slide in enumerate(presentation.slides, start=1):
        parts = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text:
                parts.append(shape.text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    parts.append("\t".join(cell.text for cell in row.cells))
        text = "\n".join(parts).strip()
        if text:
            slides.append((f"slide {index}", text))
    return slides


def parse_ppt(path: Path) -> list[tuple[str, str]]:
    converter = shutil.which("soffice") or shutil.which("libreoffice")
    if not converter:
        raise ParseError("Legacy .ppt requires LibreOffice/soffice conversion to .pptx")
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(
            [converter, "--headless", "--convert-to", "pptx", "--outdir", tmp, str(path)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        converted = Path(tmp) / f"{path.stem}.pptx"
        if result.returncode != 0 or not converted.exists():
            raise ParseError(result.stderr.strip() or "Failed to convert .ppt to .pptx")
        return parse_pptx(converted)
