"""What the dashboard needs to recompute scores in the browser after a reviewer decision.

The pipeline stays the source of truth. This module exports the inputs of its scoring so the
dashboard can show the effect of a decision at once:

  confidence  the four factors, the per-field reading scores and the caps of each record
              (silver/confidence.py)
  risk        the business flags of each case, the severity points and the mechanisms
              (gold/risk.py)
  dollars     tax at stake per flag: fuel credit claimed without a receipt (per Log 2 trip)
              and the km shifted out of BC (per trip), from the quarterly IFTA rates
  candidates  other readings of a value, from the cross-checks and alternative OCR readings,
              each with where it comes from

build_review_model() checks that the exported inputs reproduce the pipeline's own confidence,
case scores and dollars, and stops if they don't, so the browser can't drift from the pipeline.
"""
from __future__ import annotations

import math
from collections import defaultdict

import pandas as pd

from ifta_audit.gold import risk as R
from ifta_audit.gold.reference import benchmarks, tax_rates
from ifta_audit.silver import confidence as C
from ifta_audit.silver.schema import NUMERIC as SCHEMA_NUMERIC

SOURCE_FILES = {"distance_log_1": "Distance_log_1.xlsx", "distance_log_2": "Distance_log_2.pdf",
                "fuel_invoices": "Fuel_Invoices.docx"}
JURISDICTIONS = ["ab", "bc", "sk", "mb", "on", "qc", "yt"]

# which fields each consistency check reads (silver/confidence.py TRIP_CHECKS, TXN_CHECKS)
CHECK_FIELDS = {
    "odometer vs distance": ["start_odometer", "end_odometer", "distance_km"],
    "province split vs total": ["distance_km"] + [f"km_{j}" for j in JURISDICTIONS],
    "litres x price vs total": ["litres", "price_per_litre", "total"],
    "tax vs total": ["total", "gst", "hst_federal"],
    "one total on the receipt": ["total"],
}
# P540.100 / P550.300 items and the fields that fill them
REQUIRED_FIELDS = {
    "trip date": ["trip_date"], "origin": ["origin"], "destination": ["destination"],
    "start odometer": ["start_odometer"], "end odometer": ["end_odometer"], "total distance": ["distance_km"],
    "distance by province": [f"km_{j}" for j in JURISDICTIONS], "vehicle ID": ["vehicle_id"],
    "date": ["txn_date"], "seller name": ["vendor_name"], "seller address": ["vendor_address"],
    "litres": ["litres"], "fuel type": ["fuel_product"], "price or total": ["price_per_litre", "total"],
    "purchaser name": ["purchaser"],
}
NUMERIC_FIELDS = {"start_odometer", "end_odometer", "distance_km", "litres", "price_per_litre", "total",
                  *[f"km_{j}" for j in JURISDICTIONS], *[f"fuel_{j}" for j in JURISDICTIONS]}
NO_RATE_NOTE = {
    "FUEL_WITHOUT_TRIP": "No fuel-tax amount: no IFTA rate on file for that quarter; the risk is km not reported",
    "GASOLINE_PURCHASE": "No credit at stake: gasoline is not IFTA diesel",
}


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def _clean(rec: dict) -> dict:
    return {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in rec.items()}


def source_file(doc_id: str) -> str:
    parent, _, part = doc_id.partition("#")
    parent, part = parent.split(":")[0], part.split(":")[0]
    name = SOURCE_FILES.get(parent, parent)
    if part.startswith("p"):
        return f"{name}, page {int(part[1:])}"
    if part.startswith("img"):
        return f"{name}, image {int(part[3:])}"
    return name


def _score_inputs(rec: dict, kind: str, fv: pd.DataFrame, flags: pd.DataFrame, reviewed=frozenset()) -> dict:
    """The same steps as silver/confidence.py _score, kept apart so the browser can redo them."""
    trip = kind == "trip"
    key_fields = (C.TRIP_KEY_FIELDS + [k for k in rec if k.startswith(("km_", "fuel_")) and _num(rec[k])]
                  if trip else C.TXN_KEY_FIELDS)
    required = C.TRIP_REQUIRED if trip else C.TXN_REQUIRED
    checks = C.TRIP_CHECKS if trip else C.TXN_CHECKS
    missing_key = C.TRIP_MISSING_KEY if trip else C.TXN_MISSING_KEY
    codes = set(flags.code)

    conf = {}
    for v in fv[fv.selected].itertuples():
        conf[v.field] = None if v.confidence != v.confidence else v.confidence
    caps = {f.field: (C.FIELD_CAP[f.code], f.code) for f in flags.itertuples()
            if f.code in C.FIELD_CAP and f.field and f.field not in reviewed}
    per_field, cause = {}, {}
    for name in key_fields:
        if name in conf:
            per_field[name] = 1.0 if conf[name] is None else conf[name] / 100
        if name in caps:
            per_field[name] = min(per_field.get(name, 1.0), caps[name][0])
    for name, (cap, code) in caps.items():
        per_field.setdefault(name, cap)
        cause[name] = C.CAP_LABEL[code]

    missing = [n for n, present in required.items() if not present(rec)]
    applicable = [{"name": n, "failed": bool(fb & codes), "fields": CHECK_FIELDS.get(n, [])}
                  for n, applies, fb in checks if applies(rec)]
    # the factors are recomputed at full precision: the silver table rounds them to 3 decimals, and
    # rounding twice would put the browser 0.1 away from the pipeline on some records
    reliability = C.RELIABILITY.get(rec["source_type"], 0.8)
    for code, penalty in C.RELIABILITY_PENALTY.items():
        if code in codes:
            reliability -= penalty
    n_failed = sum(c["failed"] for c in applicable)
    factors = {
        "extraction": min(per_field.values()) if per_field else 1.0,
        "consistency": 1 - n_failed / len(applicable) if applicable else 0.5,
        "completeness": 1 - len(missing) / len(required),
        "reliability": max(reliability, 0.0),
    }
    rel_reasons = [c.lower().replace("_", " ") for c in C.RELIABILITY_PENALTY if c in codes and c not in C.CAP_LABEL]
    unreadable = sorted({f.field or "row" for f in flags.itertuples() if f.code in C.UNREADABLE})
    return {
        "factors": factors,
        "per_field": per_field,
        "cause": cause,
        "missing": [{"name": n, "fields": REQUIRED_FIELDS.get(n, [])} for n in missing],
        "checks": applicable,
        "missing_key": [k for k in missing_key if rec.get(k) is None],
        "unreadable": unreadable,
        "rel_reasons": rel_reasons,
        "v": {k: _num(rec.get(k)) for k in NUMERIC_FIELDS if k in rec},
        "gst": _num(rec.get("gst")), "statement": rec.get("source_type") == "statement_line",
    }


def _confidence(si: dict) -> float:
    """Python twin of the browser's recompute, used to check the export against the pipeline."""
    f = dict(si["factors"])
    if si["per_field"]:
        f["extraction"] = min(si["per_field"].values())
    score = 100 * sum(C.WEIGHTS[k] * f[k] for k in C.WEIGHTS)
    if any(c["failed"] for c in si["checks"]):
        score = min(score, C.CONTRADICTION_CAP)
    if si["missing_key"]:
        score = min(score, C.MISSING_KEY_CAP)
    if si["unreadable"]:
        score = min(score, C.UNREADABLE_CAP)
    return round(score, 1)


def _candidates(rid: str, kind: str, rec: dict, gold: dict, fv: pd.DataFrame, prev_end, next_start) -> dict:
    """Other readings of each value, each with its source. The value the pipeline used comes first."""
    out = defaultdict(list)

    def add(field, value, src):
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return
        value = round(float(value), 3) if field in NUMERIC_FIELDS else str(value)
        for c in out[field]:
            if c["v"] == value:
                if src not in c["src"]:
                    c["src"].append(src)
                return
        out[field].append({"v": value, "src": [src]})

    for v in fv.sort_values("selected", ascending=False).itertuples():
        val = v.resolved_value if isinstance(v.resolved_value, str) and v.resolved_value else v.value
        if v.field in NUMERIC_FIELDS:
            try:
                val = float(val)
            except (TypeError, ValueError):
                continue
        conf = "" if v.confidence != v.confidence else f", {v.confidence:.0f}%"
        add(v.field, val, ("value used" if v.selected else "other reading") + f" ({v.method}{conf})")

    g = lambda k: _num(rec.get(k))  # noqa: E731
    if kind == "trip":
        s, e, d = g("start_odometer"), g("end_odometer"), g("distance_km")
        prov = {j: g(f"km_{j}") for j in JURISDICTIONS}
        if s is not None and e is not None:
            add("distance_km", e - s, "end − start odometer")
        if any(prov.values()):
            add("distance_km", sum(v for v in prov.values() if v), "sum of km by province")
        if e is not None and d is not None:
            add("start_odometer", e - d, "end odometer − distance")
        if prev_end is not None:
            add("start_odometer", prev_end, "previous trip's end odometer")
        if s is not None and d is not None:
            add("end_odometer", s + d, "start odometer + distance")
        if next_start is not None:
            add("end_odometer", next_start, "next trip's start odometer")
        if d is not None:
            for j in ("ab", "bc"):
                others = sum(v for k, v in prov.items() if k != j and v)
                if prov.get(j) is not None or others:
                    add(f"km_{j}", d - others, "total km − other provinces")
        if _num(gold.get("est_km_bc")) is not None:
            add("km_bc", gold["est_km_bc"], "most likely route (route estimate)")
        if _num(gold.get("est_km_ab")) is not None:
            add("km_ab", gold["est_km_ab"], "most likely route (route estimate)")
    else:
        lit, ppl, tot = g("litres"), g("price_per_litre"), g("total")
        if ppl and tot:
            add("litres", round(tot / ppl, 3), "total ÷ price per litre")
        if lit and ppl:
            add("total", round(lit * ppl, 2), "litres × price per litre")
        if lit and tot:
            add("price_per_litre", round(tot / lit, 3), "total ÷ litres")
    return dict(out)


def build_review_model(trips_g, txns_g, s_trips, s_txns, values, dq_flags, all_flags, cases, quarters, decisions):
    reviewed = {}
    for rid, name in decisions.values:
        reviewed.setdefault(rid, set()).add(name)
    dismissed = decisions.dismissed()
    rates = tax_rates()
    l_per_km = dict(zip(quarters.quarter, quarters.l_per_100km / 100))
    tol = benchmarks()["split_tolerance_km"]

    # ---- confidence inputs, per record
    score_in = {}
    fv_by = dict(tuple(values.groupby("record_id")))
    fl_by = dict(tuple(dq_flags.groupby("record_id")))
    empty_fv, empty_fl = values.iloc[0:0], dq_flags.iloc[0:0]
    for kind, df, key in (("trip", s_trips[s_trips.duplicate_of.isna()], "trip_id"), ("txn", s_txns, "transaction_id")):
        for rec in df.to_dict("records"):
            rec = _clean(rec)
            si = _score_inputs(rec, kind, fv_by.get(rec[key], empty_fv), fl_by.get(rec[key], empty_fl),
                               reviewed.get(rec[key], frozenset()))
            if _confidence(si) != rec["confidence"]:
                raise ValueError(f"confidence export does not match the pipeline for {rec[key]}: "
                                 f"{_confidence(si)} vs {rec['confidence']}")
            score_in[rec[key]] = si

    # ---- tax at stake per flag
    money = []
    credit_flag = next((f.flag_id for f in all_flags.itertuples() if f.code == "FUEL_CLAIMED_WITHOUT_RECEIPTS"), None)
    for t in trips_g[(trips_g.source_type == "scanned_form") & trips_g.quarter.notna()].itertuples():
        q = t.quarter
        ra, rb = rates.get(("AB", q)), rates.get(("BC", q))
        fa, fb = _num(t.fuel_ab) or 0.0, _num(t.fuel_bc) or 0.0
        if credit_flag and ra is not None and rb is not None and (fa or fb):
            money.append({"id": f"credit:{t.trip_id}", "rid": t.trip_id, "flag": credit_flag, "kind": "credit",
                          "q": q, "fuel_ab": fa, "fuel_bc": fb, "rate_ab": ra, "rate_bc": rb,
                          "amount": round(fa * ra + fb * rb, 2)})
    split_flag = {f.record_id: f.flag_id for f in all_flags.itertuples() if f.code == "PROVINCE_SPLIT_IMPLAUSIBLE"}
    for t in trips_g[trips_g.split_flagged.fillna(False).astype(bool)].itertuples():
        q = t.quarter
        gap = rates.get(("BC", q), 0) - rates.get(("AB", q), 0)
        money.append({"id": f"split:{t.trip_id}", "rid": t.trip_id,
                      "flag": split_flag.get(t.trip_id), "kind": "split", "q": q,
                      "est_km_bc": _num(t.est_km_bc), "km_bc": _num(t.km_bc), "distance_km": _num(t.distance_km),
                      "l_per_km": round(l_per_km.get(q, 0), 6), "gap": round(gap, 4), "tol_km": tol,
                      "amount": _num(t.tax_impact_cad)})
    known_flags = set(all_flags.flag_id)
    for m in money:
        if m["flag"] not in known_flags:
            raise ValueError(f"money item {m['id']} points at a flag that does not exist: {m['flag']}")

    # ---- cases: which business flags and dollars belong to each
    case_of = {}
    for c in cases.itertuples():
        for rid in [r for r in str(c.records or "").split("; ") if r]:
            case_of.setdefault(rid, c.case_id)
    doc_case = {}
    for t in trips_g[trips_g.source_type == "scanned_form"].itertuples():
        if t.trip_id in case_of:
            doc_case.setdefault(t.source_doc, case_of[t.trip_id])
    case_ids = set(cases.case_id)

    def case_for(rid):
        return case_of.get(rid) or (rid if rid in case_ids else None) or doc_case.get(rid)

    bus = all_flags[all_flags.category == "BUS"]
    case_flags, case_money = defaultdict(list), defaultdict(list)
    for f in bus.itertuples():
        c = case_for(f.record_id)
        if c:
            case_flags[c].append(f.flag_id)
    for m in money:
        c = case_for(m["rid"]) if m["kind"] == "split" else case_for("distance_log_2")
        if c:
            case_money[c].append(m["id"])

    pts = R.SEVERITY_POINTS
    flag_info = {f.flag_id: f for f in bus.itertuples()}
    money_by = {m["id"]: m for m in money}
    for c in cases.itertuples():
        by_code = defaultdict(list)
        for fid in case_flags[c.case_id]:
            if fid not in dismissed:
                by_code[flag_info[fid].code].append(pts[flag_info[fid].severity])
        score = sum(max(p) * (1 + R.REPEAT_BONUS * (len(p) - 1)) for p in by_code.values())
        dollars = sum(money_by[i]["amount"] for i in case_money[c.case_id]
                      if money_by[i]["amount"] > 0 and money_by[i]["flag"] not in dismissed)
        score += min(R.MAX_DOLLAR_POINTS, dollars / R.DOLLARS_PER_POINT)
        if abs(score - c.case_score) > 0.11 or abs(dollars - c.dollars_at_stake) > 0.05:
            raise ValueError(f"case export does not match the pipeline for {c.case_id}: "
                             f"score {score:.1f} vs {c.case_score}, dollars {dollars:.2f} vs {c.dollars_at_stake}")

    # ---- candidate values
    cands = {}
    t_sorted = {}
    for doc, g in trips_g[trips_g.start_odometer.notna()].groupby("source_doc"):
        g = g.sort_values("start_odometer")
        ids, starts, ends = list(g.trip_id), list(g.start_odometer), list(g.end_odometer)
        for i, tid in enumerate(ids):
            prev_end = _num(ends[i - 1]) if i else None
            next_start = _num(starts[i + 1]) if i + 1 < len(ids) else None
            # only neighbours that continue this trip's odometer are evidence for it
            s, e = _num(starts[i]), _num(ends[i])
            ok = lambda a, b: a is not None and b is not None and abs(a - b) <= 1000  # noqa: E731
            t_sorted[tid] = (prev_end if ok(prev_end, s) else None, next_start if ok(next_start, e) else None)
    gold_by = {t["trip_id"]: _clean(t) for t in trips_g.to_dict("records")}
    for t in s_trips[s_trips.duplicate_of.isna()].to_dict("records"):
        t = _clean(t)
        pe, ns = t_sorted.get(t["trip_id"], (None, None))
        cands[t["trip_id"]] = _candidates(t["trip_id"], "trip", t, gold_by.get(t["trip_id"], {}),
                                          fv_by.get(t["trip_id"], empty_fv), pe, ns)
    for t in s_txns.to_dict("records"):
        t = _clean(t)
        cands[t["transaction_id"]] = _candidates(t["transaction_id"], "txn", t, {},
                                                 fv_by.get(t["transaction_id"], empty_fv), None, None)

    rec_ids = set(trips_g.trip_id) | set(txns_g.transaction_id)
    doc_flags = [{"id": f.flag_id, "rid": f.record_id, "code": f.code, "cat": f.category, "sev": f.severity,
                  "reason": f.reason, "field": f.field if isinstance(f.field, str) else None,
                  "case": case_for(f.record_id), "file": source_file(f.record_id)}
                 for f in all_flags.itertuples() if f.record_id not in rec_ids]

    return {
        "model": {
            "weights": C.WEIGHTS, "bands": C.BANDS, "unreadable_cap": C.UNREADABLE_CAP,
            "contradiction_cap": C.CONTRADICTION_CAP, "missing_key_cap": C.MISSING_KEY_CAP,
            "sev_points": R.SEVERITY_POINTS, "repeat_bonus": R.REPEAT_BONUS,
            "dollars_per_point": R.DOLLARS_PER_POINT, "max_dollar_points": R.MAX_DOLLAR_POINTS,
            "mechanisms": {k: sorted(v) for k, v in R.MECHANISMS.items()}, "second_share": R.SECOND_CASE_SHARE,
            "km_tol": 1, "money_tol": 0.05, "no_rate_note": NO_RATE_NOTE,
            "required_n": {"trip": len(C.TRIP_REQUIRED), "txn": len(C.TXN_REQUIRED)},
            "numeric_fields": sorted(SCHEMA_NUMERIC),
        },
        "score_in": score_in, "money": money, "case_flags": dict(case_flags), "case_money": dict(case_money),
        "candidates": cands, "doc_flags": doc_flags,
    }
