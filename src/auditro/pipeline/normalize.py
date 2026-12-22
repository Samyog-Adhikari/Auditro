"""Document normalization: PDF, DOCX, and images into uniform page objects."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

import pymupdf
from docx import Document as DocxDocument
from PIL import Image, ImageOps

from auditro.core.exceptions import GateError


@dataclass(frozen=True)
class NormalizedPage:
    """Single normalized page ready for OCR or direct text extraction."""

    page_no: int
    image_bytes: bytes | None
    native_text: str
    width: int
    height: int
    sha256: str


def normalize_document(
    path: Path, *, dpi: int = 300, max_pages: int = 50
) -> list[NormalizedPage]:
    """Convert a PDF, DOCX, or image file into a list of NormalizedPage records."""
    if not path.is_file():
        raise GateError(f"Document not found: {path}", code="FILE_NOT_FOUND")
    ext = path.suffix.casefold()

    if ext == ".pdf":
        return _normalize_pdf(path, dpi=dpi, max_pages=max_pages)
    if ext == ".docx":
        return _normalize_docx(path)
    if ext == ".heic":
        try:
            pillow_heif = import_module("pillow_heif")
        except ImportError as exc:
            raise GateError(
                "HEIC decoding is not installed in this build. Save the photo as JPEG or PNG.",
                code="HEIC_DECODER_MISSING",
            ) from exc
        pillow_heif.register_heif_opener()
    if ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".heic"}:
        return [_normalize_image(path)]
    raise GateError(f"Unsupported document format for normalization: {ext!r}", code="EXT-001")


def _normalize_pdf(path: Path, *, dpi: int, max_pages: int) -> list[NormalizedPage]:
    pages: list[NormalizedPage] = []
    try:
        doc: Any = pymupdf.open(str(path))  # type: ignore[no-untyped-call]
    except Exception as exc:
        raise GateError("PDF is invalid or password-protected.", code="PDF_UNREADABLE") from exc
    try:
        if len(doc) > max_pages:
            raise GateError(
                f"PDF has {len(doc)} pages; the configured limit is {max_pages}.",
                code="PAGE_LIMIT_EXCEEDED",
            )
        zoom = dpi / 72.0
        matrix: Any = pymupdf.Matrix(zoom, zoom)  # type: ignore[no-untyped-call]
        for idx, page in enumerate(doc, start=1):
            text = (page.get_text("text") or "").strip()
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            png_bytes = pix.tobytes("png")
            pages.append(
                NormalizedPage(
                    page_no=idx,
                    image_bytes=png_bytes,
                    native_text=text,
                    width=int(pix.width),
                    height=int(pix.height),
                    sha256=hashlib.sha256(png_bytes).hexdigest(),
                )
            )
    finally:
        doc.close()
    return pages


def _normalize_docx(path: Path) -> list[NormalizedPage]:
    doc = DocxDocument(str(path))
    parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    full_text = "\n".join(parts)
    return [
        NormalizedPage(
            page_no=1,
            image_bytes=None,
            native_text=full_text,
            width=0,
            height=0,
            sha256=hashlib.sha256(full_text.encode("utf-8")).hexdigest(),
        )
    ]


def _normalize_image(path: Path) -> NormalizedPage:
    with Image.open(path) as img:
        oriented = ImageOps.exif_transpose(img)
        rgb = oriented.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="PNG")
        png_bytes = buf.getvalue()
        w, h = rgb.size
    return NormalizedPage(
        page_no=1,
        image_bytes=png_bytes,
        native_text="",
        width=w,
        height=h,
        sha256=hashlib.sha256(png_bytes).hexdigest(),
    )
