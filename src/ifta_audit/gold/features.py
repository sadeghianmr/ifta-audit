"""Gold: compare records with each other, with the other sources and with reference data.

Everything here works on silver tables and adds columns or flags; silver values are never
changed. Trips on the duplicate page are left out of every calculation.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from ..silver.model import Flag
from .reference import benchmarks, estimate_routes, km_from_route, tax_rates

JURIS = ["ab", "bc", "sk", "mb", "on", "qc", "yt"]


def quarter(d: str | None) -> str | None:
    if not d:
        return None
    y, m = int(d[:4]), int(d[5:7])
    return f"{y}Q{(m - 1) // 3 + 1}"


def _text(v) -> str | None:
    # pandas 3 returns NaN, not None, for an empty text cell
    return v if isinstance(v, str) and v else None


def stops_of(t) -> list[str]:
    via = [v for v in (_text(t.get("via")) or "").split("; ") if v]
    return [s for s in [_text(t.get("origin")), *via, _text(t.get("destination"))] if s]


def add_route_features(trips: list[dict]) -> list[Flag]:
    """Compare logged distance and province split with realistic road routes.

    Length and split are separate questions. The split is judged as a share of the logged
    total, against whichever plausible route supports the logged split best, so a trip is
    only flagged when no reasonable route could explain it.
    """
    b = benchmarks()
    flags = []
    for t in trips:
        t["quarter"] = quarter(t.get("trip_date"))
        stops = stops_of(t)
        routes = estimate_routes(stops)
        dist = t.get("distance_km")
        t["route_options"] = len(routes)
        if not routes or not dist:
            continue
        closest = min(routes, key=lambda r: abs(r.total_km - dist))
        if closest.total_km == 0:
            continue  # local driving that starts and ends in the same place
        t["est_km"] = closest.total_km
        t["km_vs_est"] = round(dist / closest.total_km, 3)
        off = abs(dist - closest.total_km)
        if abs(dist / closest.total_km - 1) > b["route_tolerance"] and off > 40:
            local_or_complex = closest.total_km < 200 or len(stops) > 3
            flags.append(Flag(t["trip_id"], "ROUTE_DISTANCE_IMPLAUSIBLE", "BUS", "low" if local_or_complex else "medium",
                              f"Logged {dist:,.0f} km for {' to '.join(stops)}; a realistic road route is about "
                              f"{closest.total_km:,.0f} km ({'longer' if dist > closest.total_km else 'shorter'} by "
                              f"{off:,.0f} km, {abs(dist / closest.total_km - 1):.0%})."
                              + (" Short or multi-stop trips can legitimately add local driving." if local_or_complex else ""),
                              "distance_km", "estimate: straight-line legs x road factor; see reference/benchmarks.yaml",
                              "L1-10/L2-12"))

        logged = {j.upper(): t[f"km_{j}"] for j in JURIS if t.get(f"km_{j}")}
        if not logged:
            continue
        route_provs = {p for r in routes for p in r.by_province}
        crosses = len(route_provs) > 1
        if not crosses and set(logged) <= route_provs:
            continue  # all kilometres logged in the province the route is in
        logged_bc = logged.get("BC", 0)

        def expected_bc(r):
            share = r.by_province.get("BC", 0) / r.total_km if r.total_km else 0
            return share * dist

        best = min(routes, key=lambda r: abs(logged_bc - expected_bc(r)))
        t["est_km_bc"] = round(expected_bc(best))
        t["est_km_ab"] = round(dist - t["est_km_bc"]) if set(best.by_province) <= {"AB", "BC"} else None
        t["bc_km_diff"] = logged_bc - t["est_km_bc"]
        if abs(t["bc_km_diff"]) > max(b["split_tolerance_km"], 0.10 * dist):
            q = t["quarter"]
            gap = tax_rates().get(("BC", q), 0) - tax_rates().get(("AB", q), 0)
            under = t["bc_km_diff"] < 0
            t["split_direction"] = "BC under-reported" if under else "BC over-reported"
            share = best.by_province.get("BC", 0) / best.total_km
            route = f"via {', '.join(best.crossings)}" if best.crossings else "which stays in one province"
            flags.append(Flag(
                t["trip_id"], "PROVINCE_SPLIT_IMPLAUSIBLE", "BUS", "high" if under and gap > 0 else "medium",
                f"{' to '.join(stops)}: logged {logged_bc:,.0f} of {dist:,.0f} km in BC. The most favourable realistic "
                f"route ({route}) runs {share:.0%} in BC, which would be about {t['est_km_bc']:,.0f} km. "
                + ("Kilometres moved out of BC lower the tax owed to BC" if under else
                   "Kilometres moved into BC raise the carrier's own tax, which points to a clerical slip")
                + (f"; BC's rate exceeds AB's by ${gap:.4f}/L in {q}." if gap else "."),
                "km_by_jurisdiction", None, "L2-07/L2-08/L2-09"))
    return flags


def add_sequence_features(trips: list[dict]) -> list[Flag]:
    """Order each log by odometer and look at what happens between consecutive trips."""
    flags = []
    by_doc = defaultdict(list)
    for t in trips:
        if t.get("start_odometer") == t.get("start_odometer") and t.get("start_odometer") is not None:
            by_doc[t["source_doc"]].append(t)
    for doc, rows in by_doc.items():
        rows.sort(key=lambda t: t["start_odometer"])
        for prev, t in zip(rows, rows[1:]):
            gap = t["start_odometer"] - prev["end_odometer"] if prev.get("end_odometer") == prev.get("end_odometer") else None
            t["prev_trip_id"] = prev["trip_id"]
            t["odometer_gap_km"] = gap
            if gap is None or gap < -1 or gap > 1000:
                continue  # different vehicle or unrelated stretch of the log
            if gap > 1:
                flags.append(Flag(t["trip_id"], "UNLOGGED_DISTANCE", "BUS", "medium",
                                  f"{gap:,.0f} km on the odometer between the end of the previous trip "
                                  f"({prev.get('destination')}, {prev['end_odometer']:,.0f}) and the start of this one "
                                  f"({t.get('origin')}, {t['start_odometer']:,.0f}) are not in the log.",
                                  "start_odometer", prev["trip_id"], "L1-08"))
            elif t.get("origin") and prev.get("destination") and t["origin"] != prev["destination"]:
                jump = estimate_routes([prev["destination"], t["origin"]])
                km = jump[0].total_km if jump else None
                if km and km > 50:
                    flags.append(Flag(t["trip_id"], "LOCATION_JUMP", "BUS", "medium",
                                      f"Previous trip ended in {prev['destination']} but this one starts in {t['origin']} "
                                      f"(about {km:,.0f} km away) with no odometer change; a leg is missing or a place is wrong.",
                                      "origin", prev["trip_id"], "L2-11"))
    return flags


def add_daily_features(trips: list[dict]) -> list[Flag]:
    b = benchmarks()
    flags = []
    per_day = defaultdict(list)
    for t in trips:
        if t.get("trip_date"):
            per_day[(t["source_doc"], t["trip_date"])].append(t)
    for (doc, day), rows in per_day.items():
        km = sum(t["distance_km"] for t in rows if t.get("distance_km") == t.get("distance_km") and t.get("distance_km"))
        for t in rows:
            t["km_that_day"] = km
        if km > b["hard_limit_km_per_day"]:
            for t in rows:
                flags.append(Flag(t["trip_id"], "EXCEEDS_DRIVING_HOURS", "BUS", "high",
                                  f"{km:,.0f} km logged on {day}. At highway speed that is over "
                                  f"{km / b['typical_highway_speed_kmh']:.0f} hours of driving; one driver may drive at most "
                                  f"{b['max_driving_hours_per_day']} hours a day (SOR/2005-313).",
                                  "distance_km", None, "L1-09"))
        elif km > b["soft_limit_km_per_day"]:
            for t in rows:
                flags.append(Flag(t["trip_id"], "NEAR_DRIVING_HOURS_LIMIT", "BUS", "low",
                                  f"{km:,.0f} km on {day}, close to what one driver can cover in the "
                                  f"{b['max_driving_hours_per_day']}-hour daily limit.", "distance_km", None, "L2-16"))
    return flags


def add_fuel_features(trips: list[dict]) -> list[Flag]:
    """Trip-sheet fuel entries: litres bought against what the truck could have burned."""
    b = benchmarks()
    flags = []
    by_doc = defaultdict(list)
    for t in trips:
        if t["source_type"] == "scanned_form":
            by_doc[t["source_doc"]].append(t)
    for doc, rows in by_doc.items():
        rows.sort(key=lambda t: t["start_odometer"])
        km = sum(t["distance_km"] for t in rows if t.get("distance_km") == t.get("distance_km"))
        litres = sum(t.get(f"fuel_{j}") or 0 for t in rows for j in JURIS if t.get(f"fuel_{j}") == t.get(f"fuel_{j}"))
        l_per_km = litres / km if km else 0
        tank_range = b["tank_capacity_l"] / l_per_km if l_per_km else None
        since = 0.0
        for t in rows:
            fill = sum(t.get(f"fuel_{j}") or 0 for j in JURIS if t.get(f"fuel_{j}") == t.get(f"fuel_{j}"))
            t["fuel_litres"] = fill
            t["fuel_nearby_sheet"] = bool(fill) or since == 0
            since += t.get("distance_km") or 0
            t["km_since_last_fill"] = since
            if tank_range and since > tank_range and not fill:
                flags.append(Flag(t["trip_id"], "NO_FUEL_BEYOND_TANK_RANGE", "BUS", "medium",
                                  f"{since:,.0f} km since the last recorded fuel; a full tank (about "
                                  f"{b['tank_capacity_l']:,} L at the log's own {l_per_km * 100:.1f} L/100 km) lasts about "
                                  f"{tank_range:,.0f} km. Fuel is missing from the log.", "fuel", None, "L2-13"))
            if fill:
                burned = since * l_per_km
                if fill > b["tank_capacity_l"]:
                    flags.append(Flag(t["trip_id"], "FILL_EXCEEDS_TANK", "BUS", "medium",
                                      f"{fill:,.0f} L in one entry is more than a truck's tanks hold "
                                      f"(about {b['tank_capacity_l']:,} L, an assumption).", "fuel", None, "L2-04"))
                elif fill > burned + 400:
                    flags.append(Flag(t["trip_id"], "FILL_EXCEEDS_USE", "BUS", "medium",
                                      f"{fill:,.0f} L bought, but only about {burned:,.0f} L could have been burned "
                                      f"since the previous fill ({since:,.0f} km at the log's own average).",
                                      "fuel", None, "L2-04"))
                since = 0.0
    return flags


OCR_CONFUSIONS = {frozenset(p) for p in ["08", "17", "38", "56", "68", "14", "49", "35"]}


def one_digit_misread(a: str, b: str) -> bool:
    """True if two dates differ in a single digit that OCR commonly confuses (0/8, 1/7, ...)."""
    if not a or not b or len(a) != len(b):
        return False
    diffs = [(x, y) for x, y in zip(a, b) if x != y]
    return len(diffs) == 1 and frozenset(diffs[0]) in OCR_CONFUSIONS


def match_receipts(trips: list[dict], txns: list[dict]) -> list[Flag]:
    """Link each fuel purchase to the trip it belongs to, by place and date.

    A receipt matches a trip whose route passes within a set distance of the station on the
    same day (+-1). If the dates differ by one commonly misread digit, it still matches and
    the date is flagged. If the date is unreadable, the readable year is used, and a match is
    accepted only when exactly one trip fits.
    """
    b = benchmarks()
    flags = []
    for x in txns:
        x["matched_trip_id"] = None
        x["match_rule"] = None
        if not x.get("city"):
            continue
        near = []
        for t in trips:
            dist = km_from_route(x["city"], stops_of(t))
            if dist is not None and dist <= b["receipt_trip_max_km"]:
                near.append((dist, t))
        if not near:
            continue

        def days(t):
            if t.get("trip_date") and x.get("txn_date"):
                return abs((date.fromisoformat(t["trip_date"]) - date.fromisoformat(x["txn_date"])).days)
            return None

        same_day = [(days(t), d, t) for d, t in near if days(t) is not None and days(t) <= b["receipt_trip_max_days"]]
        misread = [(d, t) for d, t in near if one_digit_misread(x.get("txn_date"), t.get("trip_date"))]
        year = re.search(r"(19|20)\d{2}", str(x.get("txn_date_raw") or ""))
        by_year = [(d, t) for d, t in near if not x.get("txn_date") and year and (t.get("trip_date") or "")[:4] == year.group(0)]

        if same_day:
            _, dist, t = min(same_day, key=lambda c: (c[0], c[1]))
            x["match_rule"] = "same place and date"
        elif misread:
            dist, t = min(misread, key=lambda c: c[0])
            x["match_rule"] = "same place, date differs by one misread digit"
            flags.append(Flag(x["transaction_id"], "RECEIPT_DATE_LIKELY_MISREAD", "EXT", "medium",
                              f"Receipt date read as {x['txn_date']}; the trip through {x['city']} is on {t['trip_date']}. "
                              "The two differ by a single digit that OCR often confuses, so the receipt date was most "
                              "likely misread. Check the image.", "txn_date", t["trip_id"], "FI-14"))
        elif len(by_year) == 1:
            dist, t = by_year[0]
            x["match_rule"] = "same place and year; receipt date unreadable"
        else:
            if x.get("txn_date"):
                dated = [(days(t), d, t) for d, t in near if days(t) is not None]
                if dated:
                    n_days, dist, t = min(dated, key=lambda c: (c[0], c[1]))
                    x["nearest_trip_id"], x["nearest_trip_days"] = t["trip_id"], n_days
            continue
        x["matched_trip_id"], x["km_from_route"] = t["trip_id"], round(dist)
        x["nearest_trip_days"] = days(t)
        t.setdefault("matched_txn_ids", []).append(x["transaction_id"])
        if x.get("total") and t.get("distance_km"):
            x["cost_per_km"] = round(x["total"] / t["distance_km"], 3)
    for t in trips:
        # nearby fuel: a matched receipt (typed log) or a fuel entry on this trip or the trip before (trip sheet)
        t["fuel_nearby"] = bool(t.get("matched_txn_ids")) or bool(t.get("fuel_nearby_sheet"))
    return flags


def fuel_flags(trips: list[dict], txns: list[dict]) -> list[Flag]:
    flags = []
    for x in txns:
        if not x.get("matched_trip_id") and x["source_type"] == "statement_line" or \
                (x.get("fuel_type") == "diesel" and not x.get("matched_trip_id")):
            if x.get("city") and x.get("txn_date"):
                reason = (f"{x.get('litres') or 0:,.0f} L of {x.get('fuel_type')} bought in {x['city']} on {x['txn_date']}, "
                          "but no trip in any log passes there within a day. Fuel with no matching travel is the "
                          "classic over-claimed credit.")
            else:
                reason = (f"{x.get('litres') or 0:,.0f} L of {x.get('fuel_type')}; the station and date can't be read, so "
                          "the purchase can't be tied to any trip.")
            flags.append(Flag(x["transaction_id"], "FUEL_WITHOUT_TRIP", "BUS",
                              "high" if x.get("fuel_type") == "diesel" else "medium", reason, None, None, "FI-08/X-02"))
        trip = next((t for t in trips if t["trip_id"] == x.get("matched_trip_id")), None)
        if trip and x.get("litres") and trip.get("distance_km"):
            need = trip["distance_km"] * benchmarks()["fleet_l_per_100km"] / 100
            cover = x["litres"] / need
            x["fuel_coverage_of_trip"] = round(cover, 3)
            others = [i for i in (trip.get("matched_txn_ids") or []) if i != x["transaction_id"]]
            if cover < 0.25 and not others:
                flags.append(Flag(x["transaction_id"], "FUEL_FAR_BELOW_TRIP_NEED", "BUS", "high" if cover < 0.10 else "medium",
                                  f"This is the only fuel in the package for {trip['trip_id']} ({trip['distance_km']:,.0f} km). "
                                  f"A heavy truck needs about {need:,.0f} L for that distance "
                                  f"({benchmarks()['fleet_l_per_100km']} L/100 km, NRCan); {x['litres']:g} L covers {cover:.0%}. "
                                  "Either the truck's fuel is missing from the package or this receipt belongs to a smaller vehicle.",
                                  "litres", trip["trip_id"], "FI-01"))

    # the same purchase presented twice: identical amounts on different receipts
    seen = defaultdict(list)
    for x in txns:
        if x.get("litres") and x.get("total"):
            seen[(round(x["litres"], 3), round(x["total"], 2), x.get("price_per_litre"))].append(x)
    for group in seen.values():
        if len(group) > 1:
            for x in group:
                others = [o for o in group if o is not x]
                flags.append(Flag(x["transaction_id"], "RECEIPT_COPIED", "BUS", "high",
                                  f"Same litres, price and total as {', '.join(o['transaction_id'] for o in others)} "
                                  f"({', '.join(str(o.get('txn_date')) for o in others)}, "
                                  f"{', '.join(str(o.get('vendor_name')) for o in others)}). Two genuine purchases "
                                  "matching to the tenth of a litre is very unlikely.", None, None, "FI-02"))

    by_doc = defaultdict(list)
    for t in trips:
        by_doc[t["source_doc"]].append(t)
    for doc, rows in by_doc.items():
        claimed = sum(t.get("fuel_litres") or 0 for t in rows)
        receipts = sum(1 for t in rows if t.get("matched_txn_ids"))
        if claimed and not receipts:
            dates = sorted(t["trip_date"] for t in rows if t.get("trip_date"))
            flags.append(Flag(doc, "FUEL_CLAIMED_WITHOUT_RECEIPTS", "BUS", "high",
                              f"{claimed:,.0f} L of fuel recorded on the trip sheets between {dates[0]} and {dates[-1]}, "
                              "and not one receipt in the package covers that period. Tax-paid fuel credits need receipts.",
                              None, None, "L2-13/X-01"))
    return flags


def vehicles_in_log(trips: list[dict]) -> list[Flag]:
    """Odometers only go up, so readings that fall over time mean more than one vehicle."""
    flags = []
    by_doc = defaultdict(list)
    for t in trips:
        if t.get("trip_date") and t.get("start_odometer") == t.get("start_odometer"):
            by_doc[t["source_doc"]].append(t)
    for doc, rows in by_doc.items():
        rows.sort(key=lambda t: t["trip_date"])
        piles: list[float] = []
        for t in rows:
            fits = [i for i, last in enumerate(piles) if last <= t["start_odometer"]]
            if fits:
                i = max(fits, key=lambda i: piles[i])
                piles[i] = t["end_odometer"]
            else:
                piles.append(t["end_odometer"])
        if len(piles) > 1:
            flags.append(Flag(doc, "SEVERAL_VEHICLES_IN_ONE_LOG", "BUS", "medium",
                              f"Odometer readings go backwards over time; the dated trips need at least {len(piles)} "
                              "different vehicles, and the log identifies none of them.", "vehicle_id", None, "L1-03"))
    return flags
