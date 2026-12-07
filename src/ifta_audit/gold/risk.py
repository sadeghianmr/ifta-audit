"""Risk scoring and audit cases.

Risk counts business findings only (category BUS). Extraction problems already lower the
confidence score; counting them here as well would blur the two questions.

Records that point at each other (a receipt and its trip, two trips with the same odometer
readings, a receipt and its copy, consecutive trips with a gap between them) are joined into
one case, and cases are what an auditor would open. All fuel bought with no travel is one case
too: in one carrier's file it is a single question to put to the carrier. A case scores the severity of each
distinct kind of finding, a little extra for repeats, and the dollars at stake where a tax
rate is known.
"""
from __future__ import annotations

import re
from collections import defaultdict

import pandas as pd

SEVERITY_POINTS = {"high": 40, "medium": 20, "low": 5, "info": 0}
REPEAT_BONUS = 0.1
DOLLARS_PER_POINT = 100
MAX_DOLLAR_POINTS = 40
UNMATCHED_FUEL = "fuel_without_trips"

# each finding is evidence for one way a carrier can underpay
MECHANISMS = {
    "Distance shifted between provinces, fuel claimed without support": {
        "PROVINCE_SPLIT_IMPLAUSIBLE", "FUEL_CLAIMED_WITHOUT_RECEIPTS", "ROUTE_DISTANCE_IMPLAUSIBLE", "LOCATION_JUMP",
        "UNLOGGED_DISTANCE", "FILL_EXCEEDS_USE", "FILL_EXCEEDS_TANK", "NO_FUEL_BEYOND_TANK_RANGE",
        "FUEL_ECONOMY_OUT_OF_RANGE", "ROUTE_STAT_OUTLIER", "ML_ANOMALY", "NEAR_DRIVING_HOURS_LIMIT"},
    "Fabricated or copied evidence": {
        "RECEIPT_COPIED", "IMAGE_FROM_RECEIPT_GENERATOR", "DUPLICATE_ODOMETER_RANGE", "PHONE_PROVINCE_MISMATCH",
        "POSTAL_PROVINCE_MISMATCH", "EXCEEDS_DRIVING_HOURS", "FUEL_FAR_BELOW_TRIP_NEED", "ROUND_ODOMETER",
        "SEVERAL_VEHICLES_IN_ONE_LOG"},
    "Fuel bought with no travel": {"FUEL_WITHOUT_TRIP"},
    "Fuel not eligible for credit": {"GASOLINE_PURCHASE"},
}
SECOND_CASE_SHARE = 0.5     # a second case of the same kind is listed if it scores at least half the first
ID_PATTERN = re.compile(r"(distance_log_\d+(?:#p\d+)?:r\d+|fuel_invoices#img\d+:[tl]\d+)")


class _Groups:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def join(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def record_risk(flags: pd.DataFrame, confidence: dict[str, float]) -> pd.DataFrame:
    bus = flags[flags.category == "BUS"].copy()
    bus["points"] = bus.severity.map(SEVERITY_POINTS)
    rows = []
    for rid, g in bus.groupby("record_id"):
        score = 0.0
        for code, c in g.groupby("code"):
            score += c.points.max() * (1 + REPEAT_BONUS * (len(c) - 1))
        conf = confidence.get(rid)
        top = g.sort_values("points", ascending=False)
        rows.append({
            "record_id": rid,
            "risk_points": round(score, 1),
            "confidence": conf,
            # a finding on a trusted record is worth acting on first; one on a shaky record needs checking first
            "priority": round(score * (0.6 + 0.4 * (conf if conf is not None else 100) / 100), 1),
            "findings": "; ".join(dict.fromkeys(top.code)),
            "top_reason": top.reason.iloc[0],
        })
    return pd.DataFrame(rows).sort_values("priority", ascending=False)


def build_cases(flags: pd.DataFrame, trips: pd.DataFrame, txns: pd.DataFrame, dollars: dict[str, float],
                dismissed: set[str] = frozenset()) -> pd.DataFrame:
    """Group records into cases with every flag; score them without the flags a reviewer dismissed."""
    g = _Groups()
    for r in trips.itertuples():
        g.find(r.trip_id)
        if r.source_type == "scanned_form":
            g.join(r.trip_id, r.source_doc)  # one vehicle, one case
    for r in txns.itertuples():
        g.find(r.transaction_id)
        if isinstance(r.matched_trip_id, str):
            g.join(r.transaction_id, r.matched_trip_id)
        if r.source_type == "statement_line":
            g.join(r.transaction_id, r.doc_id)
    for r in flags.itertuples():
        rid = r.record_id
        if rid.startswith("distance_log_2"):
            g.join(rid, "distance_log_2")
        g.find(rid)
        if r.code == "FUEL_WITHOUT_TRIP":
            g.join(rid, UNMATCHED_FUEL)  # one carrier's file: all fuel with no travel is one question
        if r.category != "BUS":
            continue
        for other in ID_PATTERN.findall(f"{r.reason} {r.evidence or ''}"):
            if other != rid:
                g.join(rid, other)

    members = defaultdict(set)
    for node in list(g.parent):
        members[g.find(node)].add(node)

    bus = flags[(flags.category == "BUS") & ~flags.flag_id.isin(dismissed)].copy()
    bus["points"] = bus.severity.map(SEVERITY_POINTS)
    bus["case"] = bus.record_id.map(lambda x: g.find(x))
    rows = []
    for case, ids in members.items():
        f = bus[bus.case == case]
        if f.empty:
            continue
        score = sum(c.points.max() * (1 + REPEAT_BONUS * (len(c) - 1)) for _, c in f.groupby("code"))
        money = sum(dollars.get(i, 0.0) for i in ids)
        score += min(MAX_DOLLAR_POINTS, money / DOLLARS_PER_POINT)
        by_mech = {}
        for m, codes in MECHANISMS.items():
            hit = f[f.code.isin(codes)]
            if not hit.empty:
                by_mech[m] = sum(c.points.max() * (1 + REPEAT_BONUS * (len(c) - 1)) for _, c in hit.groupby("code"))
        eligible = {m: v for m, v in by_mech.items() if m != "Fuel not eligible for credit"} or by_mech
        rows.append({
            "case_id": case,
            "mechanism": max(eligible, key=eligible.get) if eligible else None,
            "records": "; ".join(sorted(i for i in ids if ":" in i)),
            "n_records": sum(1 for i in ids if ":" in i),
            "findings": "; ".join(f"{code} x{len(c)}" for code, c in
                                  f.sort_values("points", ascending=False).groupby("code", sort=False)),
            "high_findings": int((f.severity == "high").sum()),
            "dollars_at_stake": round(money, 2),
            "case_score": round(score, 1),
        })
    out = pd.DataFrame(rows).sort_values("case_score", ascending=False).reset_index(drop=True)
    out.insert(0, "rank", out.index + 1)
    return out


def audit_priorities(cases: pd.DataFrame, n: int = 3) -> pd.DataFrame:
    """One case per kind of problem, strongest kind first, so the top list covers different risks."""
    picks = []
    for mech, g in cases.dropna(subset=["mechanism"]).groupby("mechanism", sort=False):
        g = g.sort_values("case_score", ascending=False)
        lead = g.iloc[0]
        second = g.iloc[1] if len(g) > 1 and g.iloc[1].case_score >= SECOND_CASE_SHARE * lead.case_score else None
        picks.append({
            "mechanism": mech, "case_id": lead.case_id, "case_score": lead.case_score,
            "dollars_at_stake": lead.dollars_at_stake, "records": lead.records, "findings": lead.findings,
            "also_case_id": None if second is None else second.case_id,
            "also_records": None if second is None else second.records,
            "also_findings": None if second is None else second.findings,
        })
    out = pd.DataFrame(picks).sort_values("case_score", ascending=False).head(n).reset_index(drop=True)
    out.insert(0, "priority", out.index + 1)
    return out
