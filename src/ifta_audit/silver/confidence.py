"""Record confidence: how far the captured data can be trusted to match the source document.

This is not a risk score. A forged receipt that was read perfectly scores high here; its
suspicious content is handled by the risk scoring in gold. Four factors, each 0-1:

  extraction    lowest OCR confidence among the key fields; typed values count as 1.0,
                formula results as 0.6, handwritten 0.6, overwritten 0.3
  completeness  share of the fields IFTA requires (P550.300 receipts, P540.100 trip logs)
  consistency   share of the arithmetic checks the record passes; 0.5 if nothing can be checked
  reliability   who produced the record: vendor statement > vendor receipt > carrier's typed log,
                reduced for duplicates, pre-auth slips and hand edits

score = 100 x (0.35 extraction + 0.25 consistency + 0.25 completeness + 0.15 reliability),
capped at 79 (Medium) when the record fails its own arithmetic or is missing a key value
(date, odometers, distance, litres), and at 50 (Low) when a key value can't be read at all.
Bands: High >= 80, Medium 60-79, Low < 60. The weights and caps were chosen by comparing ten
schemes against expected bands set by an LLM; see analysis/compare_confidence_schemes.py.
"""
from __future__ import annotations

from collections import defaultdict

from .model import FieldValue, Flag

WEIGHTS = {"extraction": 0.35, "consistency": 0.25, "completeness": 0.25, "reliability": 0.15}
BANDS = [(80, "High"), (60, "Medium"), (0, "Low")]
UNREADABLE_CAP = 50
CONTRADICTION_CAP = 79      # a record that fails its own arithmetic can't be High
MISSING_KEY_CAP = 79        # nor can one missing a value the audit depends on
TRIP_MISSING_KEY = ["trip_date", "start_odometer", "end_odometer", "distance_km"]
TXN_MISSING_KEY = ["txn_date", "litres"]

TRIP_KEY_FIELDS = ["trip_date", "start_odometer", "end_odometer", "distance_km", "origin", "destination"]
TXN_KEY_FIELDS = ["txn_date", "litres", "total", "fuel_product", "vendor_name"]

TRIP_REQUIRED = {  # P540.100
    "trip date": lambda t: t.get("trip_date"),
    "origin": lambda t: t.get("origin"),
    "destination": lambda t: t.get("destination"),
    "start odometer": lambda t: _num(t.get("start_odometer")),
    "end odometer": lambda t: _num(t.get("end_odometer")),
    "total distance": lambda t: _num(t.get("distance_km")),
    "distance by province": lambda t: any(_num(t.get(f"km_{j}")) for j in ("ab", "bc", "sk", "mb", "on", "qc", "yt")),
    "vehicle ID": lambda t: t.get("vehicle_id"),
}
TXN_REQUIRED = {  # P550.300
    "date": lambda t: t.get("txn_date"),
    "seller name": lambda t: t.get("vendor_name"),
    "seller address": lambda t: t.get("vendor_address"),
    "litres": lambda t: _num(t.get("litres")),
    "fuel type": lambda t: t.get("fuel_type"),
    "price or total": lambda t: _num(t.get("price_per_litre")) or _num(t.get("total")),
    "vehicle ID": lambda t: t.get("vehicle_id"),
    "purchaser name": lambda t: t.get("purchaser"),
}
RELIABILITY = {"statement_line": 0.95, "receipt_image": 0.9, "typed_spreadsheet": 0.8, "scanned_form": 0.8}
RELIABILITY_PENALTY = {"DUPLICATE_COPY": 0.2, "PREAUTH_RECEIPT": 0.2, "HANDWRITTEN_ENTRY": 0.2,
                       "OVERWRITTEN_VALUE": 0.3, "VALUE_FROM_FORMULA": 0.2}
FIELD_CAP = {"VALUE_FROM_FORMULA": 0.6, "HANDWRITTEN_ENTRY": 0.6, "OVERWRITTEN_VALUE": 0.3}
UNREADABLE = {"VALUE_UNREADABLE", "DATE_UNPARSEABLE"}
CAP_LABEL = {"VALUE_FROM_FORMULA": "calculated by a formula, not observed",
             "HANDWRITTEN_ENTRY": "added by hand", "OVERWRITTEN_VALUE": "overwritten by hand"}


def _label(field: str) -> str:
    if field.startswith(("km_", "fuel_")):
        kind, prov = field.split("_")
        return f"{prov.upper()} {'km' if kind == 'km' else 'fuel'}"
    return field.replace("_", " ")


def _num(x):
    return x if isinstance(x, (int, float)) and x == x else None


def _band(score: float) -> str:
    return next(name for floor, name in BANDS if score >= floor)


def _score(record: dict, key_fields, required, checks, field_conf, flags_here, missing_key, reviewed=frozenset()) -> dict:
    codes = {f.code for f in flags_here}
    reasons = []

    # extraction
    # a field a reviewer has checked against the document counts as fully read, whatever its source
    caps = {f.field: FIELD_CAP[f.code] for f in flags_here if f.code in FIELD_CAP and f.field and f.field not in reviewed}
    per_field = {}
    for name in key_fields:
        if name in field_conf:
            c = field_conf[name]
            per_field[name] = 1.0 if c is None else c / 100
        if name in caps:
            per_field[name] = min(per_field.get(name, 1.0), caps[name])
    for name, cap in caps.items():
        if name not in per_field:
            per_field[name] = cap
    extraction = min(per_field.values()) if per_field else 1.0
    if extraction < 0.9:
        weakest = min(per_field, key=per_field.get)
        cause = next((CAP_LABEL[f.code] for f in flags_here if f.code in CAP_LABEL and f.field == weakest), None)
        reasons.append(f"{_label(weakest)} {cause}" if cause else f"{_label(weakest)} read at {per_field[weakest]:.0%}")

    # completeness
    missing = [name for name, present in required.items() if not present(record)]
    completeness = 1 - len(missing) / len(required)
    if missing:
        reasons.append("missing " + ", ".join(missing))

    # consistency
    applicable = [(name, failed_by) for name, applies, failed_by in checks if applies(record)]
    failed = []
    if applicable:
        failed = [name for name, failed_by in applicable if failed_by & codes]
        consistency = 1 - len(failed) / len(applicable)
        reasons += [f"fails: {name}" for name in failed]
    else:
        consistency = 0.5
        reasons.append("no arithmetic to check it against")

    # reliability
    reliability = RELIABILITY.get(record["source_type"], 0.8)
    for code, penalty in RELIABILITY_PENALTY.items():
        if code in codes:
            reliability -= penalty
            if code not in CAP_LABEL:
                reasons.append(code.lower().replace("_", " "))
    reliability = max(reliability, 0.0)

    factors = {"extraction": extraction, "consistency": consistency,
               "completeness": completeness, "reliability": reliability}
    score = 100 * sum(WEIGHTS[k] * v for k, v in factors.items())
    if failed:
        score = min(score, CONTRADICTION_CAP)
    absent = [k.replace("_", " ") for k in missing_key if record.get(k) is None or record.get(k) != record.get(k)]
    if absent:
        score = min(score, MISSING_KEY_CAP)
    if codes & UNREADABLE:
        score = min(score, UNREADABLE_CAP)
        reasons.insert(0, "a key value can't be read")
    return {
        **{f"conf_{k}": round(v, 3) for k, v in factors.items()},
        "confidence": round(score, 1),
        "confidence_band": _band(score),
        "confidence_reasons": "; ".join(reasons) or None,
    }


TRIP_CHECKS = [
    ("odometer vs distance",
     lambda t: all(_num(t.get(k)) is not None for k in ("start_odometer", "end_odometer", "distance_km")),
     {"ODOMETER_DISTANCE_MISMATCH", "ODOMETER_NOT_INCREASING"}),
    ("province split vs total",
     lambda t: any(_num(t.get(f"km_{j}")) for j in ("ab", "bc", "sk", "mb", "on", "qc", "yt")),
     {"JURISDICTION_SPLIT_MISMATCH"}),
]
TXN_CHECKS = [
    ("litres x price vs total",
     lambda t: all(_num(t.get(k)) is not None for k in ("litres", "price_per_litre", "total")),
     {"ARITHMETIC_MISMATCH"}),
    ("tax vs total",
     lambda t: _num(t.get("total")) is not None and any(_num(t.get(k)) is not None for k in ("gst", "hst_federal")),
     {"TAX_MISMATCH"}),
    ("one total on the receipt",
     lambda t: _num(t.get("total")) is not None,
     {"CONFLICTING_VALUES"}),
]


def score_records(trips: list[dict], txns: list[dict], fields: list[FieldValue], flags: list[Flag],
                  reviewed: dict[str, set] | None = None) -> None:
    reviewed = reviewed or {}
    conf = defaultdict(dict)
    for f in fields:
        if f.selected:
            conf[f.record_id][f.field] = f.confidence
    by_record = defaultdict(list)
    for f in flags:
        by_record[f.record_id].append(f)

    for t in trips:
        t.update(_score(t, TRIP_KEY_FIELDS + [k for k in t if k.startswith(("km_", "fuel_")) and _num(t[k])],
                        TRIP_REQUIRED, TRIP_CHECKS, conf[t["trip_id"]], by_record[t["trip_id"]], TRIP_MISSING_KEY,
                        reviewed.get(t["trip_id"], frozenset())))
    for t in txns:
        t.update(_score(t, TXN_KEY_FIELDS, TXN_REQUIRED, TXN_CHECKS, conf[t["transaction_id"]],
                        by_record[t["transaction_id"]], TXN_MISSING_KEY, reviewed.get(t["transaction_id"], frozenset())))
