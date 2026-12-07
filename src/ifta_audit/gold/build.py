from __future__ import annotations

from dataclasses import asdict
from io import BytesIO

import pandas as pd

from ..silver.schema import TRANSACTIONS, TRIPS, conform
from ..review_log import load as load_decisions
from ..storage import Store
from .aggregates import ifta_quarters, trends
from .features import (add_daily_features, add_fuel_features, add_route_features, add_sequence_features,
                       fuel_flags, match_receipts, vehicles_in_log)
from .detect import ml_detection, monthly_economy, route_outliers
from .reference import tax_rates
from .risk import audit_priorities, build_cases, record_risk


GOLD_TRIP_COLUMNS = [
    "quarter", "route_options", "est_km", "km_vs_est", "est_km_bc", "est_km_ab", "bc_km_diff", "split_direction",
    "split_flagged", "tax_impact_cad", "prev_trip_id", "odometer_gap_km", "km_that_day", "fuel_litres",
    "km_since_last_fill", "fuel_nearby_sheet", "fuel_nearby", "matched_txn_ids", "year",
]
GOLD_TXN_COLUMNS = [
    "matched_trip_id", "match_rule", "nearest_trip_id", "nearest_trip_days", "km_from_route", "cost_per_km",
    "fuel_coverage_of_trip", "year",
]
GOLD_NUMERIC = ["route_options", "est_km", "km_vs_est", "est_km_bc", "est_km_ab", "bc_km_diff", "tax_impact_cad",
                "odometer_gap_km", "km_that_day", "fuel_litres", "km_since_last_fill", "nearest_trip_days",
                "km_from_route", "cost_per_km", "fuel_coverage_of_trip"]


def _numeric(df: pd.DataFrame) -> pd.DataFrame:
    for c in GOLD_NUMERIC:
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    return df


ML_COLUMNS = ["route_key", "bc_share", "route_z_distance", "route_z_bc_share", "split_gap_share",
              "fuel_per_km_since_fill", "if_score", "if_outlier", "lof_score", "lof_outlier", "cluster",
              "cluster_label", "cluster_distance", "kmeans_outlier", "ml_votes", "anomaly_score", "anomaly_outlier"]
MIN_TRIPS_FOR_ML = 20


def read(store: Store, zone: str, name: str) -> pd.DataFrame:
    return pd.read_parquet(BytesIO(store.read_bytes(f"{zone}/{name}/{name}.parquet")))


def write(store: Store, name: str, df: pd.DataFrame, partition: list[str] | None = None) -> None:
    """Parquet per table; partitioned tables get Hive-style folders (quarter=2022Q2/) Athena can prune."""
    if not partition:
        buf = BytesIO()
        df.to_parquet(buf, index=False)
        store.write_bytes(f"gold/{name}/{name}.parquet", buf.getvalue())
        return
    for keys, part in df.groupby([df[c].fillna("unknown") for c in partition]):
        keys = keys if isinstance(keys, tuple) else (keys,)
        path = "/".join(f"{c}={k}" for c, k in zip(partition, keys))
        buf = BytesIO()
        part.drop(columns=partition).to_parquet(buf, index=False)
        store.write_bytes(f"gold/{name}/{path}/part-0.parquet", buf.getvalue())


def _records(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()} for r in df.to_dict("records")]


def build_gold(store: Store, run_id: str) -> dict[str, int]:
    trips_all = read(store, "silver", "trips")
    trips = _records(trips_all[trips_all.duplicate_of.isna()])
    txns = _records(read(store, "silver", "transactions"))

    flags = []
    flags += add_route_features(trips)
    flags += add_sequence_features(trips)
    flags += add_daily_features(trips)
    flags += add_fuel_features(trips)
    flags += match_receipts(trips, txns)
    flags += fuel_flags(trips, txns)
    flags += vehicles_in_log(trips)

    split_flagged = {f.record_id for f in flags if f.code == "PROVINCE_SPLIT_IMPLAUSIBLE"}
    trips_df = _numeric(conform(trips, TRIPS + GOLD_TRIP_COLUMNS))
    trips_df["split_flagged"] = trips_df.trip_id.isin(split_flagged)
    trips_df["matched_txn_ids"] = trips_df.get("matched_txn_ids", pd.Series(dtype=object)).apply(
        lambda v: "; ".join(v) if isinstance(v, list) else None)
    trips_df["year"] = trips_df.trip_date.str[:4]

    quarters = ifta_quarters(trips_df)
    l_per_km = dict(zip(quarters.quarter, quarters.l_per_100km / 100))
    for f in flags:
        if f.code == "PROVINCE_SPLIT_IMPLAUSIBLE":
            t = trips_df[trips_df.trip_id == f.record_id].iloc[0]
            gap = tax_rates().get(("BC", t.quarter), 0) - tax_rates().get(("AB", t.quarter), 0)
            impact = -t.bc_km_diff * l_per_km.get(t.quarter, 0) * gap
            trips_df.loc[trips_df.trip_id == f.record_id, "tax_impact_cad"] = round(impact, 2)
            f.evidence = f"tax effect about ${impact:,.2f} (km shifted x {l_per_km.get(t.quarter, 0) * 100:.1f} L/100 km x rate gap)"

    trend_df = trends(trips_df)
    sheet = trips_df[trips_df.source_type == "scanned_form"].copy()
    clusters = pd.DataFrame(columns=["cluster", "trips", "median_km", "median_bc_share", "median_fill_l", "outliers", "label"])
    if len(sheet) >= MIN_TRIPS_FOR_ML:
        sheet["rule_flagged"] = sheet.trip_id.isin({f.record_id for f in flags})
        flags += route_outliers(sheet)
        flags += monthly_economy(trend_df)
        ml_flags, clusters = ml_detection(sheet, run_id)
        flags += ml_flags
        trips_df = trips_df.merge(sheet[["trip_id", *ML_COLUMNS]], on="trip_id", how="left")
    else:
        print(f"gold: {len(sheet)} trip-sheet trips, too few for the statistical and ML checks; skipped")
        trips_df = trips_df.reindex(columns=[*trips_df.columns, *ML_COLUMNS])

    decisions = load_decisions(store)
    flags_df = pd.DataFrame([asdict(f) for f in flags])
    flags_df.insert(0, "flag_id", flags_df.record_id + ":" + flags_df.code + ":" + flags_df.field.fillna(""))
    flags_df["review_status"] = flags_df.flag_id.map(decisions.flag_status)
    txns_df = _numeric(conform(txns, TRANSACTIONS + GOLD_TXN_COLUMNS))
    txns_df["year"] = txns_df.txn_date.str[:4]
    for df in (trips_df, txns_df, flags_df, quarters):
        df["run_id"] = run_id

    write(store, "trips", trips_df, partition=["source_doc", "year"])
    write(store, "transactions", txns_df, partition=["year"])
    write(store, "risk_flags", flags_df)
    write(store, "trends", trend_df)
    clusters["run_id"] = run_id
    write(store, "trip_clusters", clusters)
    write(store, "ifta_quarters", quarters)

    silver_flags = read(store, "silver", "dq_flags")
    silver_flags = silver_flags[~silver_flags.record_id.isin(trips_all[trips_all.duplicate_of.notna()].trip_id)]
    all_flags = pd.concat([silver_flags.drop(columns=["run_id"]), flags_df.drop(columns=["run_id"])], ignore_index=True)
    confidence = {**dict(zip(trips_all.trip_id, trips_all.confidence)),
                  **dict(zip(txns_df.transaction_id, txns_df.confidence))}
    credits = (quarters.fuel_bought_ab * quarters.rate_ab + quarters.fuel_bought_bc * quarters.rate_bc).sum()
    dollars = {"distance_log_2": round(float(credits), 2)}
    dollars.update({t: v for t, v in zip(trips_df.trip_id, trips_df.get("tax_impact_cad", pd.Series(dtype=float)))
                    if v == v and v > 0})
    # a business flag a reviewer dismissed stays in the tables (with its review_status) but no longer scores
    dismissed = decisions.dismissed()
    for r in all_flags[all_flags.flag_id.isin(dismissed)].itertuples():   # its dollars go with it
        if r.code in ("FUEL_CLAIMED_WITHOUT_RECEIPTS", "PROVINCE_SPLIT_IMPLAUSIBLE"):
            dollars.pop(r.record_id, None)
    risk = record_risk(all_flags[~all_flags.flag_id.isin(dismissed)], confidence)
    cases = build_cases(all_flags, trips_df, txns_df, dollars, dismissed)
    priorities = audit_priorities(cases)
    for df in (risk, cases, priorities):
        df["run_id"] = run_id
    write(store, "record_risk", risk)
    write(store, "audit_cases", cases)
    write(store, "audit_priorities", priorities)
    write(store, "review_decisions", review_table(decisions, run_id))
    write(store, "rule_scorecard", rule_scorecard(all_flags, decisions, run_id))
    return {"trips": len(trips_df), "transactions": len(txns_df), "gold_flags": len(flags_df),
            "quarters": len(quarters), "cases": len(cases), "review_decisions": len(decisions.log)}


REVIEW_COLUMNS = ["id", "ts", "reviewer", "action", "record_id", "field", "flag_id", "code", "old_value", "new_value",
                  "source", "reason", "ref", "run_id"]


def review_table(decisions, run_id: str) -> pd.DataFrame:
    """The review log as a table: every decision, and whether it is still in force."""
    df = pd.DataFrame([{k: (None if d.get(k) is None else str(d.get(k))) for k in REVIEW_COLUMNS} for d in decisions.log],
                      columns=REVIEW_COLUMNS)
    df = df.rename(columns={"id": "decision_id", "run_id": "decided_on_run"})
    df["in_force"] = ~df.decision_id.isin(decisions.undone) & ~df.action.isin(["undo", "reset"])
    df["run_id"] = run_id
    return df


def rule_scorecard(flags: pd.DataFrame, decisions, run_id: str) -> pd.DataFrame:
    """Per rule: how often a reviewer agreed. Agreement = confirmed / (confirmed + dismissed)."""
    f = flags[["flag_id", "code", "category"]].copy()
    f["status"] = f.flag_id.map(decisions.flag_status)
    out = f.groupby(["code", "category"]).agg(
        flags=("flag_id", "size"), confirmed=("status", lambda s: int((s == "confirmed").sum())),
        dismissed=("status", lambda s: int((s == "dismissed").sum()))).reset_index()
    reviewed = out.confirmed + out.dismissed
    out["agreement"] = (out.confirmed / reviewed).where(reviewed > 0).round(3)
    out["run_id"] = run_id
    return out.sort_values(["flags", "code"], ascending=[False, True])
