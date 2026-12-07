from __future__ import annotations

import json
from dataclasses import asdict
from io import BytesIO

import pandas as pd

from ..config import DATE_CONVENTIONS
from ..extract import spreadsheet, textract
from ..ingest import load_manifest
from ..review_log import load as load_decisions
from ..storage import Store
from .checks import check_transactions, check_trips
from .confidence import score_records
from .receipts import parse_receipt
from .review import READ_FLAGS, apply_manual_review, apply_review_decisions
from .schema import DQ_FLAGS, FIELD_VALUES, TRANSACTIONS, TRIPS, conform
from .trip_sheet import mark_duplicate_pages, page_order_flag, parse_trip_sheet_page
from .trip_spreadsheet import parse_trip_spreadsheet

TABLES = ("trips", "transactions", "field_values", "dq_flags")


def _write(store: Store, name: str, df: pd.DataFrame) -> None:
    buf = BytesIO()
    df.to_parquet(buf, index=False)
    store.write_bytes(f"silver/{name}/{name}.parquet", buf.getvalue())


def build_silver(store: Store, run_id: str) -> dict[str, int]:
    trips, txns, fields, flags = [], [], [], []

    for doc in load_manifest(store):
        if doc.kind == "spreadsheet":
            payload = json.loads(store.read_bytes(spreadsheet.output_key(doc)))
            t, f, fl = parse_trip_spreadsheet(payload, DATE_CONVENTIONS.get(doc.doc_id))
            trips += t
            fields += f
            flags += fl
        elif doc.kind == "log_page" and not doc.duplicate_of:
            payload = json.loads(store.read_bytes(textract.output_key(doc, textract.TABLES)))
            t, f, fl = parse_trip_sheet_page(payload, doc.position, doc.parent_id,
                                             DATE_CONVENTIONS.get(doc.parent_id))
            trips += t
            fields += f
            flags += fl
        elif doc.kind == "receipt_image" and not doc.duplicate_of:
            payload = json.loads(store.read_bytes(textract.output_key(doc, textract.EXPENSE)))
            t, f, fl = parse_receipt(payload, doc.alt_text)
            txns += t
            fields += f
            flags += fl

    decisions = load_decisions(store)
    review_flags, reviewed = apply_review_decisions(decisions, trips, txns, fields)
    # a value a reviewer has read is no longer unreadable or missing
    flags = [f for f in flags if not (f.code in READ_FLAGS and f.field in reviewed.get(f.record_id, ()))]
    flags += review_flags

    sheets = [t for t in trips if t["source_type"] == "scanned_form"]
    flags += mark_duplicate_pages(sheets)
    for source_doc in sorted({t["source_doc"] for t in sheets}):
        flags += page_order_flag([t for t in sheets if t["source_doc"] == source_doc], source_doc)
    flags += apply_manual_review(trips)
    flags += check_trips(trips)
    flags += check_transactions(txns)
    flags = [f for f in flags if not (f.code in READ_FLAGS and f.field in reviewed.get(f.record_id, ()))]
    score_records(trips, txns, fields, flags, reviewed)

    trips_df = conform(trips, TRIPS)
    txns_df = conform(txns, TRANSACTIONS)
    fields_df = conform([asdict(f) for f in fields], FIELD_VALUES)
    flags_df = pd.DataFrame([asdict(f) for f in flags], columns=[c for c in DQ_FLAGS if c != "flag_id"])
    flags_df.insert(0, "flag_id", flags_df["record_id"] + ":" + flags_df["code"] + ":" + flags_df["field"].fillna(""))
    flags_df["review_status"] = flags_df["flag_id"].map(decisions.flag_status)
    flags_df = conform(flags_df, DQ_FLAGS)
    for df in (trips_df, txns_df, fields_df, flags_df):
        df["run_id"] = run_id

    _write(store, "trips", trips_df)
    _write(store, "transactions", txns_df)
    _write(store, "field_values", fields_df)
    _write(store, "dq_flags", flags_df)
    return {"trips": len(trips_df), "transactions": len(txns_df), "field_values": len(fields_df), "dq_flags": len(flags_df)}
