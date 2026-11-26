"""Silver checks: each record against itself. Nothing here looks at other sources."""
from __future__ import annotations

import re

from collections import defaultdict

from .model import Flag

JURISDICTIONS = ["ab", "bc", "sk", "mb", "on", "qc", "yt"]
KM_TOLERANCE = 1


def _num(x):
    return x if isinstance(x, (int, float)) else None


def check_trips(trips: list[dict]) -> list[Flag]:
    flags = []
    ends = defaultdict(set)
    for t in trips:
        if _num(t.get("end_odometer")) is not None:
            ends[t.get("source_doc", t["doc_id"])].add(t["end_odometer"])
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
        # a round reading is only suspicious when it doesn't simply continue the previous trip
        if start is not None and start % 1000 == 0 and start not in ends.get(t.get("source_doc", t["doc_id"]), set()):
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
        if start is not None and end is not None and not t.get("duplicate_of"):
            seen[(t.get("source_doc", t["doc_id"]), start, end)].append(t)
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
        by_doc[t.get("source_doc", t["doc_id"])].append(t)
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


AREA_CODES = {
    "AB": {"403", "587", "780", "825", "368"},
    "BC": {"604", "778", "250", "236", "672", "257"},
    "SK": {"306", "639", "474"},
    "MB": {"204", "431", "584"},
    "ON": {"416", "647", "437", "905", "289", "365", "742", "519", "226", "548", "382",
           "613", "343", "753", "705", "249", "683", "807"},
}
POSTAL_PREFIX = {"T": "AB", "V": "BC", "S": "SK", "R": "MB", "K": "ON", "L": "ON", "M": "ON", "N": "ON", "P": "ON"}
GST_ONLY = {"AB", "BC", "SK", "MB"}      # fuel receipts show 5% GST included; no PST on motor fuel
LOW_OCR = 80.0
MONEY_TOLERANCE = 0.05


def check_transactions(txns: list[dict]) -> list[Flag]:
    flags = []
    for t in txns:
        rid = t["transaction_id"]
        litres, ppl, total = _num(t.get("litres")), _num(t.get("price_per_litre")), _num(t.get("total"))
        prov = t.get("province")

        if litres is None:
            flags.append(Flag(rid, "MISSING_LITRES", "EXT", "high",
                              "No litres on the receipt; a fuel credit can't be supported without the quantity (P550.300).",
                              "litres", None, "FI-04/FI-05"))
        if total is None:
            flags.append(Flag(rid, "MISSING_TOTAL", "EXT", "medium", "No total amount on the receipt.",
                              "total", None, "FI-04"))
        if not t.get("txn_date_raw"):
            flags.append(Flag(rid, "MISSING_DATE", "EXT", "high", "No transaction date found.",
                              "txn_date", None, "FI-07"))

        if litres and ppl and total:
            expected = litres * ppl + (_num(t.get("gst")) or 0 if t["source_type"] == "statement_line" else 0)
            # a cent of rounding plus 0.2%: tight enough to catch a misread digit in the price
            if abs(expected - total) > MONEY_TOLERANCE + 0.002 * total:
                flags.append(Flag(rid, "ARITHMETIC_MISMATCH", "EXT", "high",
                                  f"{litres:g} L x ${ppl:.3f} = ${expected:.2f}, but the total reads ${total:.2f}.",
                                  "total", "either a misread number or an altered receipt", "FI-14"))

        fuel_total = total - (_num(t.get("non_fuel_amount")) or 0) if total else None
        if fuel_total and t["source_type"] == "receipt_image":
            total = fuel_total
            gst, fh, ph = _num(t.get("gst")), _num(t.get("hst_federal")), _num(t.get("hst_provincial"))
            if prov in GST_ONLY and gst is not None and abs(gst - total * 5 / 105) > 0.03:
                flags.append(Flag(rid, "TAX_MISMATCH", "EXT", "medium",
                                  f"GST shown ${gst:.2f}; 5% included in ${total:.2f} would be ${total * 5 / 105:.2f}.",
                                  "gst", None, None))
            if prov == "ON" and fh is not None and ph is not None:
                if abs(fh - total * 5 / 113) > 0.03 or abs(ph - total * 8 / 113) > 0.03:
                    flags.append(Flag(rid, "TAX_MISMATCH", "EXT", "medium",
                                      f"HST shown ${fh:.2f} + ${ph:.2f}; 13% included in ${total:.2f} would be "
                                      f"${total * 5 / 113:.2f} + ${total * 8 / 113:.2f}.", "hst", None, None))

        if t.get("fuel_type") == "gasoline":
            size = (f"{litres:g} L of gasoline, the size of a car or pickup fill rather than a heavy truck"
                    if litres and litres < 150 else "Gasoline purchase; heavy IFTA trucks normally run on diesel")
            flags.append(Flag(rid, "GASOLINE_PURCHASE", "BUS", "medium",
                              f"{size} ({t.get('fuel_product')}). Fuel for a vehicle that isn't IFTA-qualified "
                              "can't be credited (P550.210).", "fuel_type", None, "FI-01"))

        missing = [name for name, key in [("vehicle ID", "vehicle_id"), ("purchaser name", "purchaser"),
                                          ("seller address", "vendor_address")] if not t.get(key)]
        if missing:
            flags.append(Flag(rid, "MISSING_REQUIRED_FIELDS", "EXT", "medium",
                              f"Missing fields IFTA requires on a fuel receipt (P550.300): {', '.join(missing)}.",
                              None, None, "FI-12"))

        low = [f"{name} {c:.0f}%" for name, c in [("date", t.get("conf_date")), ("litres", t.get("conf_litres")),
                                                   ("total", t.get("conf_total"))] if _num(c) is not None and c < LOW_OCR]
        if low:
            flags.append(Flag(rid, "LOW_OCR_CONFIDENCE", "EXT", "medium",
                              f"Key values were read with low confidence ({', '.join(low)}); check against the image.",
                              None, None, "FI-07/FI-13"))

        phone = t.get("phone")
        if phone and prov in AREA_CODES and phone[:3] not in AREA_CODES[prov]:
            flags.append(Flag(rid, "PHONE_PROVINCE_MISMATCH", "BUS", "high",
                              f"Phone area code {phone[:3]} doesn't belong to {prov}; a genuine station receipt "
                              "prints a local number.", "phone", phone, "FI-02"))
        postal = t.get("postal_code")
        if postal and prov and POSTAL_PREFIX.get(postal[0]) not in (None, prov):
            flags.append(Flag(rid, "POSTAL_PROVINCE_MISMATCH", "BUS", "medium",
                              f"Postal code {postal} belongs to {POSTAL_PREFIX[postal[0]]}, not {prov}.",
                              "postal_code", None, "FI-02"))

        alt = (t.get("alt_text") or "").lower()
        if re.search(r"fake|receipt generator|generate .*receipt", alt):
            flags.append(Flag(rid, "IMAGE_FROM_RECEIPT_GENERATOR", "BUS", "high",
                              "The image's embedded description says it came from a fake receipt generator website.",
                              None, t.get("alt_text"), "FI-02/M-01"))
    return flags
