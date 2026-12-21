"""Per-client layout profile extraction using normalized bounding boxes."""
from __future__ import annotations

from dataclasses import dataclass

from auditro.pipeline.ocr_engine import OcrWord


@dataclass(frozen=True)
class LayoutProfile:
    """Saved bounding-box regions [x1, y1, x2, y2] keyed by field name."""

    client_code: str
    gate: str
    field_boxes: dict[str, list[float]]


def _iou_or_inside(word_box: list[float], region_box: list[float]) -> bool:
    wx = (word_box[0] + word_box[2]) / 2.0
    wy = (word_box[1] + word_box[3]) / 2.0
    return (
        region_box[0] <= wx <= region_box[2]
        and region_box[1] <= wy <= region_box[3]
    )


def extract_from_profile(
    words: list[OcrWord],
    profile: LayoutProfile,
) -> dict[str, tuple[str, list[float], float]]:
    """Extract field strings, union bboxes, and mean confidence from a LayoutProfile."""
    extracted: dict[str, tuple[str, list[float], float]] = {}
    for field_name, region in profile.field_boxes.items():
        if len(region) != 4:
            continue
        hits = [w for w in words if _iou_or_inside(w.bbox, region)]
        if not hits:
            continue
        text = " ".join(w.text for w in hits)
        x1 = min(w.bbox[0] for w in hits)
        y1 = min(w.bbox[1] for w in hits)
        x2 = max(w.bbox[2] for w in hits)
        y2 = max(w.bbox[3] for w in hits)
        conf = sum(w.confidence for w in hits) / len(hits)
        extracted[field_name] = (text, [x1, y1, x2, y2], conf)
    return extracted
