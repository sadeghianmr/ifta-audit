"""Build docs/dashboard.html: a single-file, offline audit dashboard from the silver and gold tables.

Everything the page needs (data, page images, script) is inside the one HTML file, so it opens
in any browser without a server or internet access.

Run after the pipeline (local mode):
    python run_pipeline.py --mode local
    python analysis/build_dashboard.py            # options: --data DIR, --out FILE
"""
import argparse
import base64
import io
import json
import re
import sys
from pathlib import Path

import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "src"))
from ifta_scenarios import scenarios  # noqa: E402
from review_model import build_review_model, source_file  # noqa: E402
from ifta_audit.review_log import load as load_decisions  # noqa: E402
from ifta_audit.storage import LocalStore  # noqa: E402

TEMPLATE = ROOT / "analysis" / "dashboard_template.html"
REVIEW_JS = ROOT / "analysis" / "review_engine.js"
SOURCE = {"distance_log_1": "Log 1", "distance_log_2": "Log 2", "fuel_invoices": "Receipts"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

# Plain-language notes for the cases an auditor opens first. Keyed by case_id; the numbers are
# the ones in docs/findings.md. A case without a note still shows its findings and records.
NOTES = {
    "distance_log_2": {
        "title": "Log 2 truck", "sub": "Jan–Jun 2022 · 7 scans",
        "points": ["52,871 L, no receipt", "Km moved out of BC: +$47"],
        "stake": "$5,722 unsupported", "stake_sub": "Alberta $3,188 · BC $2,534",
        "ask": "fuel receipts",
        "says": "52,871 L of fuel bought in Alberta and BC, with tax paid at the pump.",
        "shows": "No receipt for any of it. One trip, Agassiz to Hinton, logs 200 of 1,000 km in BC; "
                 "the route makes about 680 km more likely.",
        "matters": "Without proof, the fuel earns no tax credit: $5,722 more tax for Q1–Q2 2022. "
                   "The province split adds only $47.",
        "ask_long": "Receipts or fleet-card statements for January to June 2022, and GPS or ELD "
                    "records for the flagged trips.",
    },
    "distance_log_1:r19": {
        "title": "Copied evidence", "sub": "Log 1 rows 5 and 19",
        "points": ["Same odometer twice", "Identical receipts"],
        "stake": "No direct tax", "stake_sub": "Doubt on every receipt",
        "ask": "original receipts",
        "says": "Two trips, on 4 May 2016 and 23 Aug 2020, with the same odometer readings (41,908 to 41,938).",
        "shows": "Each has a receipt with the same litres, price and total (29.23 L at $1.129, $33.00). "
                 "Receipt 5 misspells its own station and prints a US area code.",
        "matters": "The amounts are small, but if these are copied, none of the carrier's receipts can be "
                   "relied on, including any it sends for the Log 2 truck.",
        "ask_long": "The original receipts and the vehicle's service history.",
    },
    "fuel_without_trips": {
        "title": "Fuel, no travel", "sub": "Sep 2022 · Co-op statement",
        "points": ["1,257 L in two weeks", "No trip within a day"],
        "stake": "$0 fuel tax", "stake_sub": "Km not reported → risk",
        "ask": "all September 2022 trips",
        "says": "A Co-op statement shows 1,257 L bought in Wainwright and Vermilion, 9 to 23 September 2022.",
        "shows": "No trip in any log within a day of either town.",
        "matters": "Alberta's fuel tax was $0 then, but fuel with no trips means kilometres that weren't "
                   "reported, possibly in a province that does tax fuel.",
        "ask_long": "Trip records for September 2022 for every vehicle, and which vehicle each purchase was for.",
    },
    "distance_log_1:r18": {
        "title": "3,250 km in one day", "sub": "Log 1 row 18",
        "says": "One date, Caledon, ON to Red Deer, AB: 3,250 km.",
        "shows": "Far past a 13-hour driving day. The only fuel linked to it is a 46 L gasoline receipt, "
                 "about 4% of what a heavy truck needs.",
        "matters": "Either the distance or the fuel record is wrong. It is the same kind of problem as the copied evidence "
                   "case, so it is listed under Also worth opening.",
        "ask": "fuel and trip records for that date",
    },
}


def read(data: Path, table: str) -> pd.DataFrame:
    """Read every Parquet file of a table, adding hive partition columns (key=value folders)."""
    parts = []
    for f in sorted((data / table).rglob("*.parquet")):
        df = pd.read_parquet(f)
        for seg in f.relative_to(data / table).parts[:-1]:
            if "=" in seg:
                k, v = seg.split("=", 1)
                if k not in df.columns:
                    df[k] = v
        parts.append(df)
    return pd.concat(parts, ignore_index=True)


def short_id(rid: str) -> str:
    m = re.match(r"distance_log_(\d)#p(\d+):r(\d+)", rid)
    if m:
        return f"Log {m[1]} · p{m[2]} row {int(m[3])}"
    m = re.match(r"distance_log_(\d):r(\d+)", rid)
    if m:
        return f"Log {m[1]} · row {int(m[2])}"
    m = re.match(r"fuel_invoices#img(\d+):(t|l)(\d+)", rid)
    if m:
        return f"Receipt {int(m[1])}" if m[2] == "t" else f"Receipt {int(m[1])} · line {m[3]}"
    return rid


def case_label(case_id: str) -> str:
    return {"distance_log_2": "Log 2 truck", "fuel_without_trips": "Fuel with no travel",
            "distance_log_1": "Log 1, whole log"}.get(case_id, short_id(case_id))


def place(name, prov):
    if not isinstance(name, str) or not name:
        return "?"
    return f"{name}, {prov}" if isinstance(prov, str) and prov else name


def num(v):
    return None if v is None or pd.isna(v) else float(v)


def text(v):
    return None if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v)


def image_uri(path: Path, longest: int, quality: int) -> dict:
    im = Image.open(path).convert("RGB")
    im.thumbnail((longest, longest))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return {"src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "w": im.width, "h": im.height}


def find_image(data: Path, doc_id: str) -> Path | None:
    parent, _, part = doc_id.partition("#")
    for ext in ("png", "jpeg", "jpg"):
        p = data / "bronze" / "documents" / parent / f"{part}.{ext}"
        if p.exists():
            return p
    return None


def build(data: Path) -> dict:
    trips, txns = read(data, "gold/trips"), read(data, "gold/transactions")
    s_trips, s_txns = read(data, "silver/trips"), read(data, "silver/transactions")
    dq_flags = read(data, "silver/dq_flags")
    flags = pd.concat([dq_flags, read(data, "gold/risk_flags")], ignore_index=True)
    values, risk = read(data, "silver/field_values"), read(data, "gold/record_risk")
    cases, prio = read(data, "gold/audit_cases").sort_values("rank"), read(data, "gold/audit_priorities").sort_values("priority")
    quarters, trends, clusters = read(data, "gold/ifta_quarters"), read(data, "gold/trends"), read(data, "gold/trip_clusters")

    dup_rows = set(s_trips.loc[s_trips.duplicate_of.notna(), "trip_id"])
    flags = flags[~flags.record_id.isin(dup_rows)]
    risk_by = risk.set_index("record_id")
    case_of: dict[str, list[str]] = {}
    for c in cases.itertuples():
        for rid in [r for r in str(c.records or "").split("; ") if r]:
            case_of.setdefault(rid, []).append(c.case_id)

    def rec_flags(rid):
        return [{"id": f.flag_id, "code": f.code, "cat": f.category, "sev": f.severity, "reason": f.reason,
                 "field": text(f.field)} for f in flags[flags.record_id == rid].itertuples()]

    records = []
    for t in trips.itertuples():
        fl = rec_flags(t.trip_id)
        records.append({
            "id": t.trip_id, "kind": "trip", "doc": t.doc_id, "source": SOURCE.get(t.doc_id.split("#")[0], t.doc_id),
            "short": short_id(t.trip_id), "date": text(t.trip_date),
            "what": f"{place(t.origin, t.origin_province)} → {place(t.destination, t.destination_province)}",
            "km": num(t.distance_km), "file": source_file(t.doc_id), "confidence": num(t.confidence), "band": t.confidence_band,
            "reasons": text(t.confidence_reasons), "risk": num(risk_by.risk_points.get(t.trip_id)),
            "flags": fl, "cats": sorted({f["cat"] for f in fl}), "cases": case_of.get(t.trip_id, []),
            "links": [x for x in str(t.matched_txn_ids or "").replace(",", ";").split(";") if x.strip()],
        })
    for t in txns.itertuples():
        fl = rec_flags(t.transaction_id)
        what = " · ".join(x for x in [text(t.vendor_name), place(text(t.city), text(t.province)) if text(t.city) else None,
                                      text(t.fuel_type)] if x)
        records.append({
            "id": t.transaction_id, "kind": "txn", "doc": t.doc_id, "source": "Receipts",
            "short": short_id(t.transaction_id), "date": text(t.txn_date), "what": what or "Fuel purchase",
            "litres": num(t.litres), "file": source_file(t.doc_id), "confidence": num(t.confidence), "band": t.confidence_band,
            "reasons": text(t.confidence_reasons), "risk": num(risk_by.risk_points.get(t.transaction_id)),
            "flags": fl, "cats": sorted({f["cat"] for f in fl}), "cases": case_of.get(t.transaction_id, []),
            "links": [x for x in [text(t.matched_trip_id)] if x],
        })
    rec_ids = {r["id"] for r in records}
    for r in records:
        r["links"] = [x.strip() for x in r["links"] if x.strip() in rec_ids]

    vals: dict[str, list] = {}
    for v in values[values.record_id.isin(rec_ids)].itertuples():
        loc = str(v.location or "")
        bb = re.search(r"bbox=[\d.,]+", loc)
        shown = re.sub(r"\s*bbox=[\d.,]+", "", loc).replace("commercial_driving_log_ifta_odo!", "cell ") or "found in the text"
        vals.setdefault(v.record_id, []).append({
            "f": v.field, "raw": text(v.raw_text), "val": re.sub(r"^(-?\d+)\.0$", r"\1", text(v.resolved_value) or text(v.value) or ""),
            "conf": num(v.confidence), "loc": shown if shown != "text" else "found in the text",
            "bb": bb[0] if bb else "", "sel": bool(v.selected),
            "parsed": text(v.value), "rule": text(v.resolution_rule), "method": text(v.method)})

    images = {}
    for doc in sorted({r["doc"] for r in records}):
        p = find_image(data, doc)
        if p:
            images[doc] = image_uri(p, 1700 if doc.startswith("distance_log_2") else 1200, 62)

    gt = trips[(trips.source_type == "scanned_form") & trips.quarter.notna()].copy()
    for c in ["km_ab", "km_bc", "fuel_ab", "fuel_bc"]:
        gt[c] = gt[c].fillna(0)
    sc = scenarios(gt)
    total = sc[["as_logged", "credits_disallowed", "ifta_default_4mpg"]].sum().round(2).to_dict()

    m = trends[(trends.grain == "month") & (trends.source_doc == "distance_log_2")].sort_values("period")
    months = [{"label": MONTHS[int(str(p)[5:7]) - 1], "km": num(r.km), "fuel": num(r.fuel), "l_per_100km": num(r.l_per_100km),
               "bc_share_km": num(r.bc_share_km), "bc_share_fuel": num(r.bc_share_fuel)} for p, r in zip(m.period, m.itertuples())]

    fc = (flags.groupby(["code", "category"]).agg(n=("record_id", "size"), records=("record_id", "nunique"), example=("reason", "first"))
          .reset_index().sort_values(["n", "code"], ascending=[False, True]))
    totals = flags.groupby("category").size().to_dict()

    scat = [{"id": t.trip_id, "short": short_id(t.trip_id), "km": num(t.distance_km), "bc_share": num(t.bc_share),
             "cluster": t.cluster_label, "flagged": bool(t.anomaly_outlier), "votes": int(t.ml_votes or 0)}
            for t in trips[trips.cluster_label.notna() & trips.bc_share.notna()].itertuples()]

    case_rows = [{"rank": int(c.rank), "case_id": c.case_id, "mechanism": c.mechanism, "label": case_label(c.case_id),
                  "records": [r for r in str(c.records or "").split("; ") if r], "n_records": int(c.n_records),
                  "findings": [f for f in str(c.findings or "").split("; ") if f], "dollars": num(c.dollars_at_stake),
                  "score": num(c.case_score), "priority": c.case_id in set(prio.case_id)} for c in cases.itertuples()]
    priorities = [{"case_id": p.case_id, "label": case_label(p.case_id), "dollars": num(p.dollars_at_stake)} for p in prio.itertuples()]
    also = prio[prio.also_case_id.notna() & (prio.also_case_id != "")]
    mention = None
    if len(also):
        a = also.iloc[0]
        score = cases.loc[cases.case_id == a.also_case_id, "case_score"]
        mention = {"case_id": a.also_case_id, "score": float(score.iloc[0]) if len(score) else None,
                   "text": "Log 1 row 18 · 3,250 km from Caledon, ON to Red Deer, AB on one date, with a 46 L gasoline receipt"}

    located = int((values.location.astype(str).str.contains("bbox=") | values.location.astype(str).str.contains("!")).sum())
    run_id = str(trips.run_id.iloc[0])
    decisions = load_decisions(LocalStore(data))      # the log the pipeline applied on this run
    review = build_review_model(trips, txns, s_trips, s_txns, values, dq_flags, flags, cases, quarters, decisions)
    return {
        **review, "review_log": decisions.log,
        "meta": {"run_id": run_id, "package": "3 files · 24 documents · 21 OCR pages"},
        "kpis": {"unsupported": total["credits_disallowed"] - total["as_logged"], "cases": len(cases),
                 "records": len(records), "trips": len(trips), "txns": len(txns),
                 "need_person": sum(r["band"] != "High" for r in records), "values": len(values), "located": located,
                 "flags_total": int(sum(totals.values())), "flags": {k: int(v) for k, v in totals.items()}},
        "priorities": priorities, "mention": mention, "notes": NOTES, "cases": case_rows, "records": records,
        "values": vals, "images": images,
        "scenarios": {"rows": sc.to_dict("records"), "total": total},
        "quarters": quarters[["quarter", "km_bc_logged", "km_bc_est", "tax_ab_logged", "tax_ab_est", "tax_bc_logged",
                              "tax_bc_est"]].to_dict("records"),
        "months": months, "flag_codes": fc.to_dict("records"), "flag_totals": {k: int(v) for k, v in totals.items()},
        "clusters": clusters[["label", "trips"]].to_dict("records"), "scatter": scat,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "dashboard.html")
    ap.add_argument("--json", type=Path, help="also write the embedded data as JSON (used by the engine tests)")
    args = ap.parse_args()
    payload = json.dumps(build(args.data), default=lambda o: None if pd.isna(o) else str(o), allow_nan=False,
                         separators=(",", ":")).replace("</", "<\\/")
    if args.json:
        args.json.write_text(payload.replace("<\\/", "</"), encoding="utf-8")
    html = (TEMPLATE.read_text(encoding="utf-8")
            .replace("/*__REVIEW_ENGINE__*/", REVIEW_JS.read_text(encoding="utf-8"))
            .replace("/*__DATA__*/", payload))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")
    print(f"wrote {args.out} ({len(html) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
