from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FieldValue:
    """One extracted value, with what was read, what it was parsed to, and where it came from."""

    record_id: str
    field: str
    raw_text: str | None
    value: str | None              # parsed value as text (ISO dates, plain numbers)
    confidence: float | None       # OCR confidence 0-100; None for typed sources
    doc_id: str
    location: str                  # cell reference, table cell, or Textract block id
    method: str
    resolved_value: str | None = None
    resolution_rule: str | None = None
    selected: bool = True          # False for a candidate that lost to another reading


@dataclass
class Flag:
    record_id: str
    code: str
    category: str                  # EXT extraction/record-keeping, BUS business anomaly, CTX context
    severity: str                  # high, medium, low, info
    reason: str
    field: str | None = None
    evidence: str | None = None
    register_ref: str | None = None


def as_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
