"""O5 searchable PDF output with an invisible OCR text layer."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageOps

from auditro.core.exceptions import GateError
from auditro.data.dtos import OcrPageDTO

_UNICODE_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\Nirmala.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)


def generate_searchable_pdf(
    source_path: Path,
    out_path: Path,
    *,
    ocr_pages: list[OcrPageDTO],
) -> Path:
    """Create a searchable PDF copy while retaining the original page appearance."""
    if not ocr_pages or not any(page.words for page in ocr_pages):
        raise GateError("No OCR text is available to create a searchable PDF.", code="OCR_EMPTY")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    ext = source_path.suffix.casefold()
    source_doc: Any = None
    output_doc: Any

    try:
        if ext == ".pdf":
            source_doc = pymupdf.open(str(source_path))  # type: ignore[no-untyped-call]
            output_doc = source_doc
        else:
            output_doc = pymupdf.open()  # type: ignore[no-untyped-call]
            with Image.open(source_path) as loaded_image:
                image = ImageOps.exif_transpose(loaded_image).convert("RGB")
                image_bytes = io.BytesIO()
                image.save(image_bytes, format="PNG")
            evidence = ocr_pages[0]
            width = max(1.0, evidence.width * 72.0 / 300.0)
            height = max(1.0, evidence.height * 72.0 / 300.0)
            page: Any = output_doc.new_page(width=width, height=height)
            page.insert_image(page.rect, stream=image_bytes.getvalue())

        for evidence in ocr_pages:
            if not (1 <= evidence.page_no <= len(output_doc)):
                raise GateError(
                    "OCR page does not match the source document.", code="OCR_PAGE_MISMATCH"
                )
            page = output_doc[evidence.page_no - 1]
            scale_x = page.rect.width / max(1, evidence.width)
            scale_y = page.rect.height / max(1, evidence.height)
            for word in evidence.words:
                if len(word.bbox) != 4:
                    continue
                x0, y0, _x1, y1 = word.bbox
                baseline = (x0 * scale_x, y1 * scale_y)
                fontsize = max(2.0, (y1 - y0) * scale_y * 0.8)
                try:
                    font_name = "helv"
                    if not _is_latin_text(word.text):
                        font_path = _unicode_font_path()
                        if font_path is None:
                            raise GateError(
                                "No Unicode font is installed for OCR text. Install Nirmala UI "
                                "or Noto Sans Devanagari.",
                                code="OCR_FONT_UNAVAILABLE",
                            )
                        font_name = "auditro_unicode"
                        page.insert_font(fontname=font_name, fontfile=str(font_path))
                    page.insert_text(
                        baseline,
                        word.text,
                        fontsize=fontsize,
                        fontname=font_name,
                        render_mode=3,
                        overlay=True,
                    )
                except (UnicodeEncodeError, ValueError) as exc:
                    raise GateError(
                        "The system PDF font cannot encode OCR text; install a Unicode font "
                        "and retry.",
                        code="OCR_FONT_UNAVAILABLE",
                    ) from exc

        output_doc.save(str(out_path), garbage=4, deflate=True)
        return out_path
    except GateError:
        raise
    except Exception as exc:
        raise GateError("Could not create a searchable PDF copy.", code="O5_WRITE_FAILED") from exc
    finally:
        if source_doc is not None:
            source_doc.close()


def _is_latin_text(value: str) -> bool:
    """Return whether built-in PDF fonts can encode a token."""
    try:
        value.encode("latin-1")
        return True
    except UnicodeEncodeError:
        return False


def _unicode_font_path() -> Path | None:
    """Find a system font capable of embedding Devanagari OCR text."""
    return next((path for path in _UNICODE_FONT_CANDIDATES if path.is_file()), None)
