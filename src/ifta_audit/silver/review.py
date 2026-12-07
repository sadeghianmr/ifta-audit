"""What people add on top of the machine reading.

1. Findings from looking at the scans by eye, attached to the trips they refer to. Textract tags
   every word on these sheets as PRINTED, handwritten edits included, so handwriting and
   highlighter marks come from a visual review kept in reference/manual_review.csv.
2. Reviewer decisions from the dashboard's review log (see ifta_audit/review_log.py): confirmed
   and corrected values go into the records before the checks run.
In production both are the job of a human review queue (Amazon A2I) writing to the same log.
"""
from __future__ import annotations

import csv

from ..config import REFERENCE_DIR
from .model import FieldValue, Flag, as_text
from .schema import NUMERIC


def apply_manual_review(trips: list[dict]) -> list[Flag]:
    flags = []
    with open(REFERENCE_DIR / "manual_review.csv", newline="") as f:
        notes = list(csv.DictReader(f))
    for n in notes:
        hits = [t for t in trips if t.get("source_doc") == n["doc_id"] and t.get("trip_date") == n["trip_date"]]
        for t in hits:
            flags.append(Flag(t["trip_id"], n["code"], n["category"], n["severity"], n["observation"] + ".",
                              None if n["field"] == "row" else n["field"], f"source: {n['source']}",
                              n["register_ref"]))
    return flags


# flags that say a value could not be read or is missing: a reviewer's reading replaces them
READ_FLAGS = {"VALUE_UNREADABLE", "DATE_UNPARSEABLE", "MISSING_DATE", "MISSING_LITRES", "MISSING_TOTAL"}


def apply_review_decisions(decisions, trips: list[dict], txns: list[dict], fields: list[FieldValue]) -> tuple[list[Flag], dict[str, set]]:
    """Put reviewer readings into the records before the checks run, so every check sees them.

    The original reading stays in bronze and in field_values.raw_text/value; the reviewer's value
    goes in resolved_value with who, when and why. Returns a context flag per correction and the
    fields each record had reviewed (they count as fully read in the confidence score).
    """
    records = {t["trip_id"]: t for t in trips} | {t["transaction_id"]: t for t in txns}
    by_field = {}
    for fv in fields:
        if fv.selected:
            by_field.setdefault((fv.record_id, fv.field), []).append(fv)
    flags, reviewed = [], {}
    for (rid, name), d in decisions.values.items():
        rec = records.get(rid)
        if rec is None:
            continue
        who = f"{d.get('reviewer') or 'reviewer'} ({d['ts'][:16].replace('T', ' ')})"
        if d["action"] == "confirm_value":
            reviewed.setdefault(rid, set()).add(name)
            for fv in by_field.get((rid, name), []):
                fv.confidence = 100.0
                fv.resolution_rule = f"confirmed by {who}: {d.get('reason') or 'matches the document'}"
            continue
        new = d.get("new_value")
        if name in NUMERIC:
            try:
                new = float(new)
            except (TypeError, ValueError):
                continue        # not a number: the correction is ignored and the field stays as read
        reviewed.setdefault(rid, set()).add(name)
        old = rec.get(name)
        rec[name] = new
        rule = f"corrected by {who}: {d.get('reason')} [decision {d['id']}]"
        rows = by_field.get((rid, name))
        if rows:
            for fv in rows:
                fv.resolved_value, fv.resolution_rule, fv.confidence = as_text(new), rule, 100.0
        else:
            fields.append(FieldValue(rid, name, None, None, 100.0, rec.get("doc_id"), "review log", "reviewer",
                                     as_text(new), rule, True))
        flags.append(Flag(rid, "REVIEWER_CORRECTION", "CTX", "info",
                          f"{name.replace('_', ' ')} corrected from {as_text(old)} to {as_text(new)} by {who}: {d.get('reason')}.",
                          name, f"decision {d['id']}", None))
    return flags, reviewed
