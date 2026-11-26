"""Scanned IFTA trip sheets (Textract AnalyzeDocument TABLES) to silver trip rows.

Columns are found by header text, not position, so a sheet with an extra or missing
province column still maps correctly. A cell holding several stops ("Nisku to Grande
Prairie") keeps the first as origin and the rest as via points.
"""
from __future__ import annotations

import re

from .dates import date_candidates
from .model import FieldValue, Flag
from .places import match_place

JURIS = "AB|BC|SK|MB|ON|QC|YT"
HEADER_PATTERNS = [
    (r"STARTING\s*POINT", "origin"),
    (r"DESTINATION", "destination"),
    (r"START\s*KM", "start_odometer"),
    (r"END\s*KM", "end_odometer"),
    (r"TOTAL\s*KM", "distance_km"),
    (rf"\b({JURIS})\s*KMS?\b", "km_{}"),
    (rf"\b({JURIS})\s*FUEL\b", "fuel_{}"),
    (r"\bDATE\b", "trip_date"),
]
NUMERIC = ("start_odometer", "end_odometer", "distance_km")


class Table:
    def __init__(self, response: dict, page: int):
        self.page = page
        blocks = {b["Id"]: b for b in response["Blocks"]}
        self.cells = {}
        for b in response["Blocks"]:
            if b["BlockType"] != "CELL":
                continue
            ids = [i for r in b.get("Relationships", []) if r["Type"] == "CHILD" for i in r["Ids"]]
            words = [blocks[i] for i in ids if blocks[i]["BlockType"] == "WORD"]
            self.cells[(b["RowIndex"], b["ColumnIndex"])] = {
                "text": " ".join(w["Text"] for w in words),
                "confidence": min((w["Confidence"] for w in words), default=None),
                "cell_confidence": b["Confidence"],
                "bbox": b["Geometry"]["BoundingBox"],
                "header": "COLUMN_HEADER" in b.get("EntityTypes", []),
            }
        self.n_rows = max(r for r, _ in self.cells)
        self.n_cols = max(c for _, c in self.cells)

    def location(self, r: int, c: int) -> str:
        b = self.cells[(r, c)]["bbox"]
        return f"p{self.page} table r{r} c{c} bbox={b['Left']:.3f},{b['Top']:.3f},{b['Width']:.3f},{b['Height']:.3f}"


def _columns(t: Table) -> tuple[dict[int, str], list[str]]:
    mapping, extra = {}, []
    for c in range(1, t.n_cols + 1):
        head = t.cells.get((1, c), {}).get("text", "")
        for pattern, name in HEADER_PATTERNS:
            m = re.search(pattern, head, re.I)
            if m:
                mapping[c] = name.format(m.group(1).lower()) if "{}" in name else name
                leftover = re.sub(pattern, "", head, flags=re.I).strip()
                if leftover:
                    extra.append(f"\"{leftover}\" written in the {head.replace(leftover, '').strip()} header")
                break
    return mapping, extra


def _stops(text: str) -> list[str]:
    return [s.strip(" ,") for s in re.split(r"\s+to\s+", text, flags=re.I) if s.strip(" ,")]


def parse_trip_sheet_page(payload: dict, page: int, source_doc: str, date_convention: str | None):
    doc_id = payload["doc_id"]
    t = Table(payload["response"], page)
    columns, header_notes = _columns(t)
    trips, fields, flags = [], [], []

    for note in header_notes:
        flags.append(Flag(doc_id, "ANNOTATION_ON_SHEET", "CTX", "info",
                          f"Handwritten note on the sheet: {note}.", None, None, "L2-06"))

    for r in range(2, t.n_rows + 1):
        row = {name: t.cells.get((r, c), {"text": ""}) for c, name in columns.items()}
        if not any(cell["text"] for cell in row.values()):
            continue
        rid = f"{doc_id}:r{r:02d}"
        if not row.get("trip_date", {}).get("text"):
            filled = [f"{name} \"{cell['text']}\"" for name, cell in row.items() if cell["text"]]
            flags.append(Flag(doc_id, "ANNOTATION_ON_SHEET", "CTX", "info",
                              f"Text below the last trip with no date ({', '.join(filled)}); treated as a note, not a trip.",
                              None, t.location(r, next(c for c, n in columns.items() if row[n]["text"])), "L2-06"))
            continue

        trip = {"trip_id": rid, "doc_id": doc_id, "source_doc": source_doc, "source_type": "scanned_form",
                "page": page, "row": r, "vehicle_id": None}
        cols = {name: c for c, name in columns.items()}

        def add(field, value, **kw):
            cell = row[field]
            fields.append(FieldValue(rid, field, cell["text"] or None, None if value is None else str(value),
                                     cell["confidence"], doc_id, t.location(r, cols[field]), "textract:tables", **kw))

        for field, cell in row.items():
            if field in ("trip_date", "origin", "destination"):
                continue
            text = cell["text"].replace(",", "").strip()
            if not text:
                trip[field] = None
                continue
            if re.fullmatch(r"\d+(\.\d+)?", text):
                trip[field] = float(text)
                add(field, trip[field])
            else:
                trip[field] = None
                add(field, None)
                flags.append(Flag(rid, "VALUE_UNREADABLE", "EXT", "high",
                                  f"{field.replace('_', ' ')} reads as \"{cell['text']}\", which isn't a number; "
                                  "the entry may be overwritten or damaged.", field,
                                  f"OCR confidence {cell['confidence']:.0f}%", "L2-04"))

        prefer = {j.upper() for j in ("ab", "bc", "sk", "mb", "on", "qc", "yt") if trip.get(f"km_{j}")}
        origin_stops = _stops(row["origin"]["text"]) if row.get("origin") else []
        dest_stops = _stops(row["destination"]["text"]) if row.get("destination") else []
        stops = origin_stops + dest_stops
        matched = []
        for i, s in enumerate(stops):
            side = "origin" if i < len(origin_stops) else "destination"
            m = match_place(s, prefer=prefer)
            matched.append(m)
            if m.place and not m.exact:
                flags.append(Flag(rid, "PLACE_SPELLING", "EXT", "low",
                                  f"\"{s}\" read as {m.place}, {m.province}"
                                  + (f" (also close: {', '.join(m.alternatives)}; chose the province this trip drove in)"
                                     if m.alternatives else "") + ".", side, f"match score {m.score}", "L2-17"))
            elif not m.place:
                flags.append(Flag(rid, "PLACE_UNMATCHED", "EXT", "medium",
                                  f"\"{s}\" doesn't match any known place.", side, None, "L2-17"))
        names = [m.place or m.raw for m in matched]
        trip["origin_raw"] = row["origin"]["text"]
        trip["destination_raw"] = row["destination"]["text"]
        trip["origin"], trip["origin_province"] = (matched[0].place, matched[0].province) if matched else (None, None)
        trip["destination"], trip["destination_province"] = (matched[-1].place, matched[-1].province) if matched else (None, None)
        trip["via"] = "; ".join(names[1:-1]) or None
        add("origin", trip["origin"])
        add("destination", trip["destination"])
        if len(stops) > 2:
            flags.append(Flag(rid, "MULTI_STOP_ENTRY", "CTX", "info",
                              f"Several stops written in one trip: {' → '.join(names)}.", "origin", None, "L2-03"))

        text = row["trip_date"]["text"]
        cands = date_candidates(text)
        trip["trip_date_raw"] = text
        if len(cands) == 1:
            trip["trip_date"] = next(iter(cands.values())).isoformat()
            add("trip_date", trip["trip_date"])
        elif date_convention in cands:
            trip["trip_date"] = cands[date_convention].isoformat()
            add("trip_date", None, resolved_value=trip["trip_date"],
                resolution_rule=f"{date_convention}; the same sheet has dates that only work day first (e.g. 31/5/22)")
        else:
            trip["trip_date"] = None
            add("trip_date", None)
            flags.append(Flag(rid, "DATE_UNPARSEABLE", "EXT", "medium", f"Date \"{text}\" can't be read.",
                              "trip_date", None, None))
        trips.append(trip)
    return trips, fields, flags


def mark_duplicate_pages(trips: list[dict]) -> list[Flag]:
    """A page scanned twice repeats every row; keep the first copy, flag the second."""
    flags = []
    by_page: dict[str, list[dict]] = {}
    for t in trips:
        by_page.setdefault(t["doc_id"], []).append(t)
    key = lambda t: (t.get("trip_date"), t.get("start_odometer"), t.get("end_odometer"))
    pages = sorted(by_page, key=lambda d: by_page[d][0]["page"])
    seen: dict[tuple, dict] = {}
    for doc_id in pages:
        rows = by_page[doc_id]
        hits = [seen[key(t)] for t in rows if key(t) in seen]
        if rows and len(hits) >= 0.8 * len(rows):
            first = hits[0]["doc_id"]
            flags.append(Flag(doc_id, "DUPLICATE_PAGE", "EXT", "high",
                              f"Page repeats {len(hits)} of its {len(rows)} trips from {first}; the same sheet was "
                              "scanned twice. Its rows are kept but excluded from totals.", None, None, "L2-02"))
            for t in rows:
                t["duplicate_of"] = seen.get(key(t), {}).get("trip_id")
        else:
            for t in rows:
                seen.setdefault(key(t), t)
    return flags


def page_order_flag(trips: list[dict], source_doc: str) -> list[Flag]:
    first = {}
    for t in trips:
        if t.get("trip_date") and not t.get("duplicate_of"):
            first[t["page"]] = min(first.get(t["page"], t["trip_date"]), t["trip_date"])
    by_page = [p for p, _ in sorted(first.items())]
    by_date = [p for p, _ in sorted(first.items(), key=lambda kv: kv[1])]
    if by_page != by_date:
        return [Flag(source_doc, "PAGES_OUT_OF_ORDER", "EXT", "low",
                     f"Pages are not in date order (page order by date: {', '.join(map(str, by_date))}); "
                     "the pipeline sorts trips by date and odometer.", None, None, "L2-01")]
    return []
