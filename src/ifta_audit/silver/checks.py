"""Silver checks: each record against itself. Nothing here looks at other sources."""
from __future__ import annotations

from collections import defaultdict

from .model import Flag

JURISDICTIONS = ["ab", "bc", "sk", "mb", "on", "qc", "yt"]
KM_TOLERANCE = 1


def _num(x):
    return x if isinstance(x, (int, float)) else None


def check_trips(trips: list[dict]) -> list[Flag]:
    flags = []
    for t in trips:
        rid = t["trip_id"]
        start, end, dist = _num(t.get("start_odometer")), _num(t.get("end_odometer")), _num(t.get("distance_km"))

        if start is not None and end is not None:
            moved = end - start
            if moved <= 0:
                flags.append(Flag(rid, "ODOMETER_NOT_INCREASING", "EXT", "high",
                                  f"End odometer ({end:,.0f}) is not higher than start ({start:,.0f}).",
                                  "end_odometer", None, None))
            elif dist is not None and abs(moved - dist) > KM_TOLERANCE:
                flags.append(Flag(rid, "ODOMETER_DISTANCE_MISMATCH", "EXT", "high",
                                  f"Odometer moved {moved:,.0f} km but the distance column says {dist:,.0f} km.",
                                  "distance_km", f"difference {dist - moved:+,.0f} km", "L1-06/L1-07"))
        if start is not None and start % 1000 == 0:
            flags.append(Flag(rid, "ROUND_ODOMETER", "BUS", "low",
                              f"Start odometer is a round number ({start:,.0f}); may be estimated, not read.",
                              "start_odometer", None, "L1-14"))

        km = {j: _num(t.get(f"km_{j}")) for j in JURISDICTIONS}
        if any(v is not None for v in km.values()) and dist is not None:
            split = sum(v for v in km.values() if v is not None)
            if abs(split - dist) > KM_TOLERANCE:
                flags.append(Flag(rid, "JURISDICTION_SPLIT_MISMATCH", "EXT", "high",
                                  f"Kilometres by province add up to {split:,.0f}, but the trip total is {dist:,.0f}.",
                                  "km_by_jurisdiction", None, "L2-10"))

    seen = defaultdict(list)
    for t in trips:
        start, end = _num(t.get("start_odometer")), _num(t.get("end_odometer"))
        if start is not None and end is not None:
            seen[(t["doc_id"], start, end)].append(t)
    for (_, start, end), group in seen.items():
        if len(group) < 2:
            continue
        for t in group:
            others = ", ".join(f"{o['trip_id']} ({o.get('trip_date') or 'no date'})" for o in group if o is not t)
            flags.append(Flag(t["trip_id"], "DUPLICATE_ODOMETER_RANGE", "BUS", "high",
                              f"Same odometer readings ({start:,.0f} to {end:,.0f}) as another trip; "
                              "a vehicle can't drive the same stretch of odometer twice.",
                              "start_odometer", f"also on {others}", "L1-04"))

    by_doc = defaultdict(list)
    for t in trips:
        by_doc[t["doc_id"]].append(t)
    for doc_id, group in by_doc.items():
        if all(not t.get("vehicle_id") for t in group):
            flags.append(Flag(doc_id, "NO_VEHICLE_ID", "EXT", "medium",
                              "No unit number or VIN anywhere in the log; IFTA trip records must identify the vehicle (P540.100).",
                              "vehicle_id", f"{len(group)} trips", "L1-01/L2-14"))
        if all(all(_num(t.get(f"km_{j}")) is None for j in JURISDICTIONS) for t in group):
            flags.append(Flag(doc_id, "NO_JURISDICTION_SPLIT", "EXT", "high",
                              "No kilometres by province; IFTA trip records must show distance per jurisdiction (P540.100).",
                              "km_by_jurisdiction", f"{len(group)} trips", "L1-02"))
    return flags
