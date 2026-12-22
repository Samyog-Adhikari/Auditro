"""Local Tesseract 5 OCR engine with Devanagari digit normalization and SHA-256 cache."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytesseract
from PIL import Image

from auditro.core.exceptions import GateError
from auditro.pipeline.ocr_preprocess import preprocess_for_ocr

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


@dataclass(frozen=True)
class OcrWord:
    """Single OCR token with bounding box [x1, y1, x2, y2] and 0..1 confidence."""

    text: str
    bbox: list[float]
    confidence: float
    page_no: int = 1


@dataclass(frozen=True)
class OcrPageResult:
    """OCR result for a single page."""

    page_no: int
    text: str
    words: list[OcrWord]
    mean_confidence: float
    from_cache: bool = False


def normalize_devanagari_digits(text: str) -> str:
    """Convert Devanagari numerals to ASCII digits (0-9)."""
    return text.translate(_DEVANAGARI_DIGITS)


class LocalOcrEngine:
    """Wraps local Tesseract 5 (`eng+nep`) with SHA-256 page caching."""

    def __init__(
        self,
        *,
        tesseract_path: str | None = None,
        langs: str = "eng+nep",
    ) -> None:
        self.langs = langs
        self._cache: dict[str, OcrPageResult] = {}
        if tesseract_path and Path(tesseract_path).is_file():
            pytesseract.pytesseract.tesseract_cmd = tesseract_path

    def recognize_page(
        self,
        image_bytes: bytes,
        *,
        page_no: int = 1,
        timeout_s: int = 120,
    ) -> OcrPageResult:
        """Run OCR on PNG/JPEG bytes, returning cached result if SHA-256 matches."""
        digest = hashlib.sha256(image_bytes).hexdigest()
        cached = self._cache.get(digest)
        if cached is not None:
            return OcrPageResult(
                page_no=page_no,
                text=cached.text,
                words=[
                    OcrWord(
                        text=word.text,
                        bbox=word.bbox,
                        confidence=word.confidence,
                        page_no=page_no,
                    )
                    for word in cached.words
                ],
                mean_confidence=cached.mean_confidence,
                from_cache=True,
            )

        with Image.open(io.BytesIO(image_bytes)) as original_image:
            original_width, original_height = original_image.size
        processed = preprocess_for_ocr(image_bytes)
        try:
            data: dict[str, list[Any]] = pytesseract.image_to_data(
                processed,
                lang=self.langs,
                output_type=pytesseract.Output.DICT,
                timeout=timeout_s,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise GateError(
                "Tesseract 5 binary not found. Configure TESSERACT_PATH in Settings.",
                code="OCR_BINARY_MISSING",
            ) from exc
        except RuntimeError as exc:
            if "timeout" not in str(exc).casefold():
                raise
            raise GateError(
                f"Tesseract exceeded the {timeout_s}s page limit.", code="OCR_PAGE_TIMEOUT"
            ) from exc

        words: list[OcrWord] = []
        texts: list[str] = []
        confs: list[float] = []
        n = len(data.get("text", []))
        for i in range(n):
            raw_tok = str(data["text"][i] or "").strip()
            if not raw_tok:
                continue
            tok = normalize_devanagari_digits(raw_tok)
            raw_conf = float(data["conf"][i])
            conf = max(0.0, min(1.0, raw_conf / 100.0)) if raw_conf >= 0 else 0.0
            proc_width = float(processed.shape[1])
            proc_height = float(processed.shape[0])
            scale_x = original_width / proc_width if proc_width else 1.0
            scale_y = original_height / proc_height if proc_height else 1.0
            x = float(data["left"][i]) * scale_x
            y = float(data["top"][i]) * scale_y
            w = float(data["width"][i]) * scale_x
            h = float(data["height"][i]) * scale_y
            words.append(
                OcrWord(
                    text=tok,
                    bbox=[x, y, x + w, y + h],
                    confidence=conf,
                    page_no=page_no,
                )
            )
            texts.append(tok)
            confs.append(conf)

        mean_conf = sum(confs) / len(confs) if confs else 0.0
        result = OcrPageResult(
            page_no=page_no,
            text=" ".join(texts),
            words=words,
            mean_confidence=mean_conf,
            from_cache=False,
        )
        self._cache[digest] = result
        return result
