"""Anchor-label proximity extractor for OCR word tokens."""
from __future__ import annotations

from dataclasses import dataclass

from auditro.pipeline.ocr_engine import OcrWord


@dataclass(frozen=True)
class AnchorMatch:
    """Value and bounding box extracted near an anchor label."""

    value: str
    bbox: list[float] | None
    ocr_conf: float
    page_no: int


def _bbox_center(bbox: list[float]) -> tuple[float, float]:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


def find_value_near_anchor(
    words: list[OcrWord],
    anchors: tuple[str, ...],
    *,
    max_y_delta: float = 24.0,
) -> AnchorMatch | None:
    """Find the nearest right-side or same-line token after any anchor phrase."""
    if not words:
        return None
    lower_words = [w.text.casefold() for w in words]

    for idx, tok in enumerate(lower_words):
        window = " ".join(lower_words[idx : idx + 3])
        matched_len = 0
        for anchor in anchors:
            parts = anchor.casefold().split()
            if len(parts) == 1 and parts[0] in tok:
                matched_len = 1
                break
            if len(parts) > 1 and window.startswith(anchor.casefold()):
                matched_len = len(parts)
                break
        if matched_len == 0:
            continue

        anchor_word = words[idx + matched_len - 1]
        _, ay = _bbox_center(anchor_word.bbox)
        candidates: list[OcrWord] = []
        for cand in words[idx + matched_len : idx + matched_len + 6]:
            if cand.text in {":", "-", "|"}:
                continue
            _, cy = _bbox_center(cand.bbox)
            if abs(cy - ay) <= max_y_delta and cand.bbox[0] >= anchor_word.bbox[0]:
                candidates.append(cand)
        if candidates:
            best = candidates[0]
            return AnchorMatch(
                value=best.text,
                bbox=best.bbox,
                ocr_conf=best.confidence,
                page_no=best.page_no,
            )
    return None
