"""Call Textract once per document and keep the response untouched in bronze.

Receipts go to AnalyzeExpense (named fields such as vendor, date, total, each with a
confidence). Scanned trip-sheet pages go to AnalyzeDocument with TABLES (cell grid with
per-cell confidence). Saved responses are reused, so local mode never calls AWS.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ..ingest import Document
from ..storage import Store

EXPENSE = "analyze_expense"
TABLES = "analyze_document_tables"

ROUTES = {"receipt_image": EXPENSE, "log_page": TABLES}


class MissingExtraction(RuntimeError):
    pass


def output_key(doc: Document, operation: str) -> str:
    return f"bronze/textract/{doc.doc_id.replace('#', '/')}.{operation}.json"


def make_client(session):
    from botocore.config import Config

    # adaptive retries back off on throttling, which matters once volumes grow
    return session.client("textract", config=Config(retries={"max_attempts": 6, "mode": "adaptive"}))


def _call(client, operation: str, body: bytes) -> dict:
    if operation == EXPENSE:
        return client.analyze_expense(Document={"Bytes": body})
    return client.analyze_document(Document={"Bytes": body}, FeatureTypes=["TABLES"])


def run_textract(store: Store, docs: list[Document], client=None, live: bool = False,
                 force: bool = False, region: str | None = None) -> dict[str, list[str]]:
    summary = {"called": [], "cached": [], "skipped": [], "missing": []}

    for doc in docs:
        operation = ROUTES.get(doc.kind)
        if operation is None:
            continue
        if doc.duplicate_of:
            summary["skipped"].append(doc.doc_id)
            continue

        key = output_key(doc, operation)
        if store.exists(key) and not force:
            summary["cached"].append(doc.doc_id)
            continue
        if not live:
            summary["missing"].append(doc.doc_id)
            continue

        response = _call(client, operation, store.read_bytes(doc.key))
        response.pop("ResponseMetadata", None)
        payload = {
            "doc_id": doc.doc_id,
            "source_key": doc.key,
            "source_sha256": doc.sha256,
            "operation": operation,
            "region": region,
            "called_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "response": response,
        }
        store.write_bytes(key, json.dumps(payload, indent=1).encode())
        summary["called"].append(doc.doc_id)

    if summary["missing"]:
        raise MissingExtraction(
            f"no saved Textract output for {len(summary['missing'])} documents; "
            "run once with --live-textract"
        )
    return summary
