from __future__ import annotations

from dataclasses import asdict
from io import BytesIO

import pandas as pd

from ..storage import Store
from .aggregates import ifta_quarters, trends
from .features import (add_daily_features, add_fuel_features, add_route_features, add_sequence_features,
                       fuel_flags, match_receipts, vehicles_in_log)
from .reference import tax_rates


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
    trips_df = pd.DataFrame(trips)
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

    flags_df = pd.DataFrame([asdict(f) for f in flags])
    flags_df.insert(0, "flag_id", flags_df.record_id + ":" + flags_df.code + ":" + flags_df.field.fillna(""))
    txns_df = pd.DataFrame(txns)
    txns_df["year"] = txns_df.txn_date.str[:4]
    for df in (trips_df, txns_df, flags_df, quarters):
        df["run_id"] = run_id

    write(store, "trips", trips_df, partition=["source_doc", "year"])
    write(store, "transactions", txns_df, partition=["year"])
    write(store, "risk_flags", flags_df)
    write(store, "trends", trends(trips_df))
    write(store, "ifta_quarters", quarters)
    return {"trips": len(trips_df), "transactions": len(txns_df), "gold_flags": len(flags_df), "quarters": len(quarters)}
