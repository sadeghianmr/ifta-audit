"""Fixed column lists for the silver tables.

Every run writes the same columns in the same order, whichever evidence has arrived, so
downstream steps and the Athena tables never meet a missing column.
"""
from __future__ import annotations

import pandas as pd

JURIS = ["ab", "bc", "sk", "mb", "on", "qc", "yt"]
CONFIDENCE = ["conf_extraction", "conf_consistency", "conf_completeness", "conf_reliability",
              "confidence", "confidence_band", "confidence_reasons"]

TRIPS = [
    "trip_id", "doc_id", "source_doc", "source_type", "page", "row", "vehicle_id",
    "origin_raw", "origin", "origin_province", "via", "destination_raw", "destination", "destination_province",
    "start_odometer", "end_odometer", "distance_km", "trip_date_raw", "trip_date",
    *[f"km_{j}" for j in JURIS], *[f"fuel_{j}" for j in JURIS], "duplicate_of", *CONFIDENCE,
]
TRANSACTIONS = [
    "transaction_id", "doc_id", "source_type", "line_no", "vendor_name", "vendor_address",
    "city_raw", "city", "province", "postal_code", "phone", "site",
    "txn_date_raw", "txn_date", "txn_time", "receipt_number", "fuel_product", "fuel_type",
    "litres", "price_per_litre", "price_before_charge", "fuel_charge_per_litre", "total", "non_fuel_amount",
    "gst", "hst_federal", "hst_provincial", "pst", "payment_method", "vehicle_id", "purchaser", "alt_text",
    "conf_date", "conf_litres", "conf_total", *CONFIDENCE,
]
FIELD_VALUES = ["record_id", "field", "raw_text", "value", "resolved_value", "resolution_rule", "confidence",
                "doc_id", "location", "method", "selected"]
DQ_FLAGS = ["flag_id", "record_id", "code", "category", "severity", "field", "reason", "evidence", "register_ref",
            "review_status"]   # confirmed or dismissed by a reviewer, else empty

NUMERIC = {
    "page", "row", "line_no", "start_odometer", "end_odometer", "distance_km", "litres", "price_per_litre",
    "price_before_charge", "fuel_charge_per_litre", "total", "non_fuel_amount", "gst", "hst_federal",
    "hst_provincial", "pst", "conf_date", "conf_litres", "conf_total", "confidence",
    "conf_extraction", "conf_consistency", "conf_completeness", "conf_reliability",
    *[f"km_{j}" for j in JURIS], *[f"fuel_{j}" for j in JURIS],
}


def conform(records: list[dict] | pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    df = records if isinstance(records, pd.DataFrame) else pd.DataFrame(records)
    extra = [c for c in df.columns if c not in columns]
    df = df.reindex(columns=columns + extra)
    for c in columns:
        if c in NUMERIC:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
        elif c == "selected":
            df[c] = df[c].astype("boolean")
        else:
            df[c] = df[c].astype("object").where(df[c].notna(), None)
    return df
