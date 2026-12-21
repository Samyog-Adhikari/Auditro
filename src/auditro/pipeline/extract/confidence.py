"""Confidence scoring and EXT-001..005 diagnostic findings for OCR extraction."""
from __future__ import annotations

from auditro.rules.models import FieldMeta, FieldStatus, Finding

DEFAULT_ACCEPT_THRESHOLD = 0.90
DEFAULT_VERIFY_THRESHOLD = 0.70


def classify_field_confidence(
    *,
    ocr_conf: float,
    pattern_matched: bool,
    accept_threshold: float = DEFAULT_ACCEPT_THRESHOLD,
) -> tuple[float, FieldStatus]:
    """Compute final field confidence and status ('accepted' vs 'unverified')."""
    factor = 1.0 if pattern_matched else 0.75
    confidence = max(0.0, min(1.0, ocr_conf * factor))
    status: FieldStatus = "accepted" if confidence >= accept_threshold else "unverified"
    return confidence, status


def build_extraction_findings(
    field_meta: dict[str, FieldMeta],
    *,
    verify_threshold: float = DEFAULT_VERIFY_THRESHOLD,
) -> list[Finding]:
    """Emit EXT-003 / EXT-004 findings when OCR fields require human verification."""
    findings: list[Finding] = []
    for field_name, meta in field_meta.items():
        if meta.status == "unverified" and meta.confidence < verify_threshold:
            findings.append(
                Finding(
                    rule_id="EXT-003",
                    severity="major",
                    message=(
                        f"OCR field {field_name} has low confidence ({meta.confidence:.2f}); "
                        "verify in OCR Verification view."
                    ),
                    fix_hint=(
                        "Inspect the highlighted bounding box and confirm or correct the value."
                    ),
                    location={"field": field_name, "page": meta.page, "bbox": meta.bbox},
                    wiki_ref="ocr-pipeline#verification",
                    evidence_confidence=meta.confidence,
                )
            )
    return findings
