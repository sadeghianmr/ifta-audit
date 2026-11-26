"""Typed trip logs (Distance_log_1.xlsx) to silver trip rows."""
from __future__ import annotations

from .dates import date_candidates
from .model import FieldValue, Flag, as_text
from .places import match_place

HEADERS = {
    "origin": "origin",
    "destination": "destination",
    "start_odometer": "start_odometer",
    "end_odometer": "end_odometer",
    "distance_km": "distance_km",
    "date": "trip_date",
}


def _column_map(cells: list[dict]) -> tuple[int, dict[str, str]]:
    header_row = min(c["row"] for c in cells)
    mapping = {}
    for c in cells:
        if c["row"] == header_row and isinstance(c["value"], str):
            name = HEADERS.get(c["value"].strip().lower())
            if name:
                mapping[c["column"]] = name
    return header_row, mapping


def parse_trip_spreadsheet(payload: dict, date_convention: str | None) -> tuple[list[dict], list[FieldValue], list[Flag]]:
    doc_id = payload["doc_id"]
    trips, fields, flags = [], [], []

    for sheet in payload["sheets"]:
        header_row, columns = _column_map(sheet["cells"])
        rows: dict[int, dict[str, dict]] = {}
        for c in sheet["cells"]:
            if c["row"] > header_row and c["column"] in columns:
                rows.setdefault(c["row"], {})[columns[c["column"]]] = c

        for row_no in sorted(rows):
            cells = rows[row_no]
            rid = f"{doc_id}:r{row_no:02d}"
            trip = {
                "trip_id": rid, "doc_id": doc_id, "source_doc": doc_id, "source_type": "typed_spreadsheet",
                "page": None, "row": row_no, "vehicle_id": None,
            }

            def add(field, cell, value, method="xlsx:cell", **kw):
                fields.append(FieldValue(rid, field, as_text(cell["formula"] or cell["value"]), as_text(value),
                                         None, doc_id, f"{sheet['sheet']}!{cell['cell']}", method, **kw))

            for side in ("origin", "destination"):
                cell = cells.get(side)
                trip[f"{side}_raw"] = cell["value"] if cell else None
                if not cell:
                    trip.update({side: None, f"{side}_province": None})
                    continue
                m = match_place(str(cell["value"]))
                trip.update({side: m.place, f"{side}_province": m.province})
                add(side, cell, m.place, method="xlsx:cell+place_match")
                if m.place is None:
                    flags.append(Flag(rid, "PLACE_UNMATCHED", "EXT", "medium",
                                      f"{side.title()} \"{m.raw}\" doesn't match any known place.", side,
                                      f"best score {m.score}", "L1-13"))
                elif not m.exact:
                    flags.append(Flag(rid, "PLACE_SPELLING", "EXT", "low",
                                      f"{side.title()} written as \"{m.raw}\", read as {m.place}, {m.province}.",
                                      side, f"match score {m.score}", "L1-13"))
                if m.stated_province and m.province and m.stated_province != m.province:
                    flags.append(Flag(rid, "PLACE_PROVINCE_CONFLICT", "EXT", "medium",
                                      f"{side.title()} says {m.stated_province} but {m.place} is in {m.province}.",
                                      side, None, "L1-13"))

            for name in ("start_odometer", "end_odometer", "distance_km"):
                cell = cells.get(name)
                value = cell["value"] if cell else None
                trip[name] = float(value) if isinstance(value, (int, float)) else None
                if not cell:
                    continue
                if cell["formula"]:
                    add(name, cell, value, method="xlsx:formula_cached_value")
                    flags.append(Flag(rid, "VALUE_FROM_FORMULA", "EXT", "medium",
                                      f"{name.replace('_', ' ').capitalize()} is calculated by a formula "
                                      f"({cell['formula']}), not recorded from the odometer.",
                                      name, f"shown value {as_text(value)}", "L1-05"))
                else:
                    add(name, cell, value)

            cell = cells.get("trip_date")
            trip["trip_date"] = None
            trip["trip_date_raw"] = as_text(cell["value"]) if cell else None
            if cell and cell["data_type"] == "d":
                trip["trip_date"] = cell["value"][:10]
                add("trip_date", cell, trip["trip_date"], method="xlsx:date_cell")
            elif cell:
                text = str(cell["value"])
                cands = date_candidates(text)
                if len(cands) == 1:
                    trip["trip_date"] = next(iter(cands.values())).isoformat()
                    add("trip_date", cell, trip["trip_date"], method="xlsx:text_date")
                    flags.append(Flag(rid, "DATE_STORED_AS_TEXT", "EXT", "low",
                                      f"Date typed as text (\"{text}\") instead of a date value.",
                                      "trip_date", None, "L1-12"))
                elif len(cands) > 1 and date_convention in cands:
                    chosen = cands[date_convention].isoformat()
                    trip["trip_date"] = chosen
                    add("trip_date", cell, None, method="xlsx:text_date",
                        resolved_value=chosen, resolution_rule=f"{date_convention} convention for {doc_id}")
                    other = [d.isoformat() for k, d in cands.items() if k != date_convention]
                    flags.append(Flag(rid, "DATE_AMBIGUOUS_RESOLVED", "CTX", "info",
                                      f"\"{text}\" could be {chosen} or {other[0]}; read as {chosen} because this "
                                      f"file's dates are day first (matching fuel receipts confirm it).",
                                      "trip_date", f"cell format {cell['number_format']}", "L1-15"))
                else:
                    add("trip_date", cell, None, method="xlsx:text_date")
                    flags.append(Flag(rid, "DATE_UNPARSEABLE", "EXT", "medium",
                                      f"Date \"{text}\" can't be read as a date.", "trip_date", None, "L1-12"))
            if trip["trip_date"] is None and not cell:
                flags.append(Flag(rid, "MISSING_DATE", "EXT", "medium",
                                  "No trip date recorded.", "trip_date", None, "L1-11"))

            trips.append(trip)
    return trips, fields, flags
