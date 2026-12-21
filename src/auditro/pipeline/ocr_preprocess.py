"""OpenCV image preprocessing for local Tesseract 5 OCR."""
from __future__ import annotations

import cv2
import numpy as np
from numpy.typing import NDArray

from auditro.core.exceptions import GateError


def preprocess_for_ocr(image_bytes: bytes) -> NDArray[np.uint8]:
    """Decode PNG/JPEG bytes and apply grayscale, upscale, denoise, and binarization."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise GateError("Unable to decode image bytes for OCR preprocessing.", code="EXT-002")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    if w > 0 and w < 1200:
        scale = 2.0
        gray = cv2.resize(
            gray,
            (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_CUBIC,
        )

    denoised = cv2.medianBlur(gray, 3)
    _, thresh = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return thresh.astype(np.uint8)
