"""Findings from looking at the scans by eye, attached to the trips they refer to.

Textract tags every word on these sheets as PRINTED, handwritten edits included, so
handwriting and highlighter marks come from a visual review kept in reference/manual_review.csv.
In production this is the job of a human review queue (Amazon A2I).
"""
from __future__ import annotations

import csv

from ..config import REPO_ROOT
from .model import Flag


def apply_manual_review(trips: list[dict]) -> list[Flag]:
    flags = []
    with open(REPO_ROOT / "reference" / "manual_review.csv", newline="") as f:
        notes = list(csv.DictReader(f))
    for n in notes:
        hits = [t for t in trips if t.get("source_doc") == n["doc_id"] and t.get("trip_date") == n["trip_date"]]
        for t in hits:
            flags.append(Flag(t["trip_id"], n["code"], n["category"], n["severity"], n["observation"] + ".",
                              None if n["field"] == "row" else n["field"], f"source: {n['source']}",
                              n["register_ref"]))
    return flags
