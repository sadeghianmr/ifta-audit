"""AWS Lambda entry points. Each reads and writes the bucket named in IFTA_BUCKET.

Step Functions passes the execution name as run_id, so every output of one pipeline run
carries the same id. Heavy libraries are imported inside each handler, so a function only
loads what its own step needs.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .config import load_settings
from .storage import aws_session, get_store


def _run_id(event) -> str:
    return (event or {}).get("run_id") or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ingest_handler(event, context):
    from .ingest import ingest

    run_id = _run_id(event)
    docs = ingest(get_store(load_settings("aws")), run_id)
    return {"run_id": run_id, "documents": len(docs), "duplicates": sum(1 for d in docs if d.duplicate_of)}


def extract_handler(event, context):
    from .extract.spreadsheet import run_spreadsheets
    from .extract.textract import make_client, run_textract
    from .ingest import load_manifest

    run_id = _run_id(event)
    settings = load_settings("aws")
    store = get_store(settings)
    docs = load_manifest(store)
    sheets = run_spreadsheets(store, docs)
    summary = run_textract(store, docs, make_client(aws_session(settings)), live=True, region=settings.region)
    return {"run_id": run_id, "spreadsheets": len(sheets), **{k: len(v) for k, v in summary.items()}}
