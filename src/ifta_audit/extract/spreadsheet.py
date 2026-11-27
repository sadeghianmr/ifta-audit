"""Read typed spreadsheets cell by cell, keeping both the formula and the value Excel shows.

A formula such as =C14+E14 in End_Odometer means the value was derived, not observed;
that matters for confidence, so the two are never merged at this stage.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time
from io import BytesIO

from ..ingest import Document
from ..storage import Store


def _plain(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


def read_workbook(data: bytes) -> dict:
    import openpyxl  # only the extraction step needs it

    formulas = openpyxl.load_workbook(BytesIO(data), data_only=False)
    values = openpyxl.load_workbook(BytesIO(data), data_only=True)

    sheets = []
    for ws in formulas.worksheets:
        shown = values[ws.title]
        cells = []
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                is_formula = cell.data_type == "f"
                cells.append({
                    "cell": cell.coordinate,
                    "row": cell.row,
                    "column": cell.column_letter,
                    "value": _plain(shown[cell.coordinate].value),
                    "formula": cell.value if is_formula else None,
                    "data_type": cell.data_type,
                    "number_format": cell.number_format,
                })
        sheets.append({"sheet": ws.title, "max_row": ws.max_row, "max_column": ws.max_column, "cells": cells})
    return {"sheets": sheets}


def output_key(doc: Document) -> str:
    return f"bronze/spreadsheet/{doc.doc_id}.json"


def run_spreadsheets(store: Store, docs: list[Document]) -> list[str]:
    done = []
    for doc in docs:
        if doc.kind != "spreadsheet":
            continue
        payload = {"doc_id": doc.doc_id, "source_key": doc.key, "source_sha256": doc.sha256}
        payload.update(read_workbook(store.read_bytes(doc.key)))
        store.write_bytes(output_key(doc), json.dumps(payload, indent=1, default=str).encode())
        done.append(doc.doc_id)
    return done
