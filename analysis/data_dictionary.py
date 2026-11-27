"""Write docs/data_dictionary.csv: every column of the 13 silver and gold tables with its type,
how often it is filled, an example value and what it means.

Run after the pipeline: python analysis/data_dictionary.py
"""
import csv
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "silver": ["trips", "transactions", "field_values", "dq_flags"],
    "gold": ["trips", "transactions", "risk_flags", "record_risk", "audit_cases", "audit_priorities",
             "ifta_quarters", "trends", "trip_clusters"],
}
PROV = {"ab": "Alberta", "bc": "British Columbia", "sk": "Saskatchewan", "mb": "Manitoba",
        "on": "Ontario", "qc": "Quebec", "yt": "Yukon"}

DESC = {
    "trip_id": "Trip key: <document>[#page]:r<row>",
    "doc_id": "Document the record was read from (file, page or image)",
    "source_doc": "Evidence file the record belongs to: distance_log_1, distance_log_2 or fuel_invoices",
    "source_type": "typed_spreadsheet, scanned_form, receipt_image or statement_line",
    "page": "Page number in the source document",
    "row": "Row number on the page or sheet",
    "vehicle_id": "Unit number or VIN as recorded; empty in both logs",
    "origin_raw": "Origin exactly as written", "origin": "Origin matched to the place list",
    "origin_province": "Province of the origin",
    "via": "Intermediate stops of a multi-stop trip",
    "destination_raw": "Destination exactly as written", "destination": "Destination matched to the place list",
    "destination_province": "Province of the destination",
    "start_odometer": "Odometer at trip start (km)", "end_odometer": "Odometer at trip end (km)",
    "distance_km": "Trip distance as recorded (km)",
    "trip_date_raw": "Date exactly as written", "trip_date": "Trip date, ISO yyyy-mm-dd (text)",
    "duplicate_of": "Set when the row repeats another row (page scanned twice); such rows are left out of gold",
    "conf_extraction": "Confidence factor: how cleanly the key values were read (0-1, weight 35%)",
    "conf_consistency": "Confidence factor: share of the record's own arithmetic checks it passes (0-1, weight 25%)",
    "conf_completeness": "Confidence factor: share of the fields IFTA requires that are present (0-1, weight 25%)",
    "conf_reliability": "Confidence factor: who produced the record and how (0-1, weight 15%)",
    "confidence": "Record confidence 0-100: can the values be trusted to match the document?",
    "confidence_band": "High (80+), Medium (60-79), Low (below 60)",
    "confidence_reasons": "Why the record lost points, in plain words",
    "run_id": "Pipeline run that wrote the row (Step Functions execution name on AWS, UTC timestamp locally)",
    "transaction_id": "Fuel purchase key: fuel_invoices#img<nn>:t1 for a receipt, :l<n> for a statement line",
    "line_no": "Line number on a multi-purchase statement",
    "vendor_name": "Station or vendor name as read", "vendor_address": "Station address as read",
    "city_raw": "City as read", "city": "City matched to the place list", "province": "Province of the station",
    "postal_code": "Postal code as read", "phone": "Station phone number as read",
    "site": "Site or station number on a statement line",
    "txn_date_raw": "Purchase date exactly as read", "txn_date": "Purchase date, ISO yyyy-mm-dd (text)",
    "txn_time": "Purchase time as read", "receipt_number": "Receipt or transaction number",
    "fuel_product": "Product name as printed", "fuel_type": "diesel or gasoline",
    "litres": "Litres purchased", "price_per_litre": "Price per litre (CAD)",
    "price_before_charge": "Price per litre before a fuel charge (CAD)",
    "fuel_charge_per_litre": "Separate fuel charge per litre, where printed (CAD)",
    "total": "Total paid (CAD)", "non_fuel_amount": "Amount for items that are not fuel (CAD)",
    "gst": "GST (CAD)", "hst_federal": "Federal part of HST (CAD)", "hst_provincial": "Provincial part of HST (CAD)",
    "pst": "PST (CAD)", "payment_method": "Card, debit or cash as printed",
    "purchaser": "Purchaser name as printed", "alt_text": "Image description stored in the Word file",
    "conf_date": "Textract confidence for the date (0-100)", "conf_litres": "Textract confidence for litres (0-100)",
    "conf_total": "Textract confidence for the total (0-100)",
    "record_id": "Trip or transaction the row is about (trip_id or transaction_id; a few gold flags use a log or month id)",
    "field": "Field name, e.g. trip_date, litres, km_bc",
    "raw_text": "Text exactly as read from the document", "value": "Parsed value (text)",
    "resolved_value": "Value chosen when the reading was ambiguous, e.g. a date format",
    "resolution_rule": "Rule that chose resolved_value",
    "location": "Where on the source the value sits: page and bounding box, or sheet!cell",
    "method": "How the value was obtained, e.g. textract:tables, expense:summary:TOTAL, xlsx:cell",
    "selected": "True for the reading that was used when a field was read more than once",
    "flag_id": "Flag key", "code": "Flag code, e.g. RECEIPT_COPIED",
    "category": "EXT (extraction or record-keeping), BUS (possible business problem), CTX (context)",
    "severity": "high, medium, low or info",
    "reason": "Plain-language explanation of the flag", "evidence": "Other records or numbers behind the flag",
    "register_ref": "Reference to the internal issue register (e.g. L2-07)",
    "quarter": "IFTA quarter, e.g. 2022Q2",
    "route_options": "Number of realistic road routes found for the stops",
    "est_km": "Estimated road distance of the closest realistic route (km)",
    "km_vs_est": "Logged distance / estimated distance",
    "est_km_bc": "BC kilometres expected: BC share of the best-fitting route x logged distance (km)",
    "est_km_ab": "AB kilometres expected on the same route (km)",
    "bc_km_diff": "Logged BC km minus est_km_bc (km); negative = BC under-reported",
    "split_direction": "BC under-reported or BC over-reported (only when the split is flagged)",
    "split_flagged": "True when the province split is implausible for every realistic route",
    "tax_impact_cad": "Tax effect of a flagged split: -bc_km_diff x quarter L/km x (BC rate - AB rate) (CAD)",
    "prev_trip_id": "Previous trip of the same log by odometer",
    "odometer_gap_km": "Start odometer minus the previous trip's end odometer (km)",
    "km_that_day": "All kilometres logged on the same date in the same log (km)",
    "fuel_litres": "Litres entered on this trip-sheet row (Log 2)",
    "km_since_last_fill": "Kilometres since the last fuel entry, this trip included (Log 2)",
    "fuel_nearby_sheet": "Log 2: fuel entered on this row, or the row follows a fill",
    "fuel_nearby": "A receipt matched to the trip (Log 1) or fuel_nearby_sheet (Log 2)",
    "matched_txn_ids": "Fuel purchases matched to the trip, separated by '; '",
    "route_key": "Stops joined with ' > ', used to compare the same route on different days",
    "bc_share": "km_bc / distance_km", "route_z_distance": "Robust z-score of distance against the same route",
    "route_z_bc_share": "Robust z-score of BC share against the same route",
    "split_gap_share": "|bc_km_diff| / distance_km",
    "fuel_per_km_since_fill": "Litres bought / km since the previous fill (Log 2)",
    "if_score": "Isolation Forest score, 0-1, higher = more unusual (model output)",
    "if_outlier": "Isolation Forest marks the trip in its top 5% (model output)",
    "lof_score": "Local Outlier Factor score, 0-1 (model output)",
    "lof_outlier": "LOF marks the trip in its top 5% (model output)",
    "cluster": "k-means behaviour group (model output)", "cluster_label": "Plain label of the group (model output)",
    "cluster_distance": "Distance to the group centre (model output)",
    "kmeans_outlier": "Distance to the group centre is in the top 5% (model output)",
    "ml_votes": "How many of the 3 models mark the trip (model output)",
    "anomaly_score": "Same as if_score (model output)", "anomaly_outlier": "ml_votes >= 2 (model output)",
    "year": "Year of the trip or purchase; 'unknown' when undated (partition column)",
    "matched_trip_id": "Trip the purchase was matched to", "match_rule": "Rule that made the match",
    "nearest_trip_id": "Closest trip in time when no match was made",
    "nearest_trip_days": "Days between the purchase and that trip",
    "km_from_route": "Distance from the station to the matched trip's route (km)",
    "cost_per_km": "Receipt total / matched trip distance (CAD/km)",
    "fuel_coverage_of_trip": "Receipt litres / litres the trip needs at 39.5 L/100 km (NRCan fleet average)",
    "risk_points": "Sum of business-flag points on the record",
    "findings": "Flag codes found, most severe first",
    "top_reason": "Reason of the most severe flag",
    "rank": "Case rank by case_score", "case_id": "Case key: the log, trip or group the case is built around",
    "mechanism": "Kind of underpayment the case points to",
    "records": "Records in the case, separated by '; '", "n_records": "Number of records in the case",
    "high_findings": "Number of high-severity business flags in the case",
    "dollars_at_stake": "Tax or credit at stake where a rate is known (CAD)",
    "case_score": "Severity points + repeats + dollar points",
    "also_case_id": "Second case of the same kind, if it scores at least half of the first",
    "also_records": "Records of that second case", "also_findings": "Findings of that second case",
    "trips": "Number of trips", "km": "Kilometres", "fuel_l": "Litres bought", "l_per_100km": "Fuel economy (L/100 km)",
    "rate_ab": "Alberta diesel rate for the quarter (CAD/L)", "rate_bc": "BC diesel rate for the quarter (CAD/L)",
    "fuel_bought_ab": "Litres bought in Alberta", "fuel_bought_bc": "Litres bought in BC",
    "km_bc_logged": "BC km as logged", "tax_bc_logged": "BC tax owed on the logged split (CAD)",
    "tax_ab_logged": "AB tax owed on the logged split (CAD)",
    "km_bc_est": "BC km with flagged trips moved to realistic routes",
    "tax_bc_est": "BC tax owed on the realistic split (CAD)", "tax_ab_est": "AB tax owed on the realistic split (CAD)",
    "bc_tax_understated": "tax_bc_est - tax_bc_logged (CAD)",
    "net_tax_understated": "Tax under (+) or over (-) reported, AB and BC together (CAD)",
    "grain": "day, week or month", "period": "The day, ISO week or month",
    "fuel": "Litres bought", "bc_share_km": "Share of km driven in BC", "bc_share_fuel": "Share of fuel bought in BC",
    "median_km": "Median trip distance in the group (km)", "median_bc_share": "Median BC share in the group",
    "median_fill_l": "Median fuel entry in the group (L)", "outliers": "Trips far from the group centre",
    "label": "Plain label of the group",
}
for p, name in PROV.items():
    DESC[f"km_{p}"] = f"Kilometres in {name} as recorded"
    DESC[f"fuel_{p}"] = f"Litres bought in {name} as recorded (Log 2)"

OVERRIDE = {
    ("silver", "field_values", "confidence"): "Textract's confidence for this one reading (0-100); empty for spreadsheet values and text-rule matches",
    ("gold", "trips", "duplicate_of"): "Always empty in gold, where duplicate rows are removed; kept for a fixed schema",
    ("gold", "transactions", "nearest_trip_id"): "For an unmatched purchase, the closest trip in time near the station",
    ("gold", "transactions", "nearest_trip_days"): "Days to the matched trip, or for an unmatched purchase to nearest_trip_id",
    ("gold", "record_risk", "priority"): "risk_points weighted by confidence: points x (0.6 + 0.4 x confidence/100)",
    ("gold", "audit_priorities", "priority"): "Audit order, 1 = first",
    ("gold", "trip_clusters", "cluster"): "k-means group number",
    ("gold", "trip_clusters", "trips"): "Trips in the group",
    ("gold", "trends", "km_bc"): "BC kilometres in the period",
    ("gold", "trends", "fuel_ab"): "Litres bought in Alberta in the period",
    ("gold", "trends", "fuel_bc"): "Litres bought in BC in the period",
}


def main() -> None:
    con = duckdb.connect()
    rows = []
    for zone, tables in TABLES.items():
        for t in tables:
            src = (f"read_parquet('{ROOT}/data/silver/{t}/*.parquet')" if zone == "silver" else
                   f"read_parquet('{ROOT}/data/gold/{t}/**/*.parquet', hive_partitioning=true, union_by_name=true)")
            n = con.sql(f"select count(*) from {src}").fetchone()[0]
            for col, typ, *_ in con.sql(f"describe select * from {src}").fetchall():
                filled, example = con.sql(
                    f'select count("{col}"), any_value("{col}"::varchar) from {src}').fetchone()
                rows.append({
                    "table": f"{zone}_{t}", "column": col, "type": typ,
                    "filled_pct": round(100 * filled / n, 1) if n else 0,
                    "example": " / ".join((example or "").split("\n"))[:60],
                    "description": OVERRIDE.get((zone, t, col), DESC.get(col, "")),
                })
    out = ROOT / "docs" / "data_dictionary.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    missing = sorted({r["column"] for r in rows if not r["description"]})
    print(f"{len(rows)} columns written to {out}" + (f"; no description: {missing}" if missing else ""))


if __name__ == "__main__":
    main()
