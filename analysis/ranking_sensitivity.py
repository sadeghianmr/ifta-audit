"""Does the top 3 depend on the scoring weights?

Rebuilds the audit cases from the saved silver and gold tables with each weight halved,
doubled or switched off, and compares the top 3 with the one the pipeline produced.
Also prints the four strongest cases with their scores.
Reads only; writes nothing. Run after the pipeline: python analysis/ranking_sensitivity.py
"""
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import ifta_audit.gold.risk as risk  # noqa: E402


def load():
    con = duckdb.connect()
    silver = lambda t: con.sql(f"select * from read_parquet('{ROOT}/data/silver/{t}/*.parquet')").df()
    gold = lambda t: con.sql(f"select * from read_parquet('{ROOT}/data/gold/{t}/**/*.parquet', "
                             "hive_partitioning=true, union_by_name=true)").df()
    trips_all = silver("trips")
    dup = set(trips_all[trips_all.duplicate_of.notna()].trip_id)
    sf = silver("dq_flags")
    flags = pd.concat([sf[~sf.record_id.isin(dup)].drop(columns=["run_id"]),
                       gold("risk_flags").drop(columns=["run_id"])], ignore_index=True)
    trips, txns, q = gold("trips"), gold("transactions"), gold("ifta_quarters")
    dollars = {"distance_log_2": float((q.fuel_bought_ab * q.rate_ab + q.fuel_bought_bc * q.rate_bc).sum())}
    dollars.update({t: v for t, v in zip(trips.trip_id, trips.tax_impact_cad) if v == v and v > 0})
    return flags, trips, txns, dollars


def main() -> None:
    flags, trips, txns, dollars = load()
    base = {"SEVERITY_POINTS": dict(risk.SEVERITY_POINTS), "REPEAT_BONUS": risk.REPEAT_BONUS,
            "DOLLARS_PER_POINT": risk.DOLLARS_PER_POINT, "MAX_DOLLAR_POINTS": risk.MAX_DOLLAR_POINTS}
    sev = base["SEVERITY_POINTS"]

    def top3(**changes):
        for k, v in {**base, **changes}.items():
            setattr(risk, k, v)
        return list(risk.audit_priorities(risk.build_cases(flags, trips, txns, dollars)).case_id)

    variants = {
        "high x0.5": {"SEVERITY_POINTS": {**sev, "high": sev["high"] / 2}},
        "high x2": {"SEVERITY_POINTS": {**sev, "high": sev["high"] * 2}},
        "high off": {"SEVERITY_POINTS": {**sev, "high": 0}},
        "medium x0.5": {"SEVERITY_POINTS": {**sev, "medium": sev["medium"] / 2}},
        "medium x2": {"SEVERITY_POINTS": {**sev, "medium": sev["medium"] * 2}},
        "medium off": {"SEVERITY_POINTS": {**sev, "medium": 0}},
        "low x0.5": {"SEVERITY_POINTS": {**sev, "low": sev["low"] / 2}},
        "low off": {"SEVERITY_POINTS": {**sev, "low": 0}},
        "low x2": {"SEVERITY_POINTS": {**sev, "low": sev["low"] * 2}},
        "all severities equal": {"SEVERITY_POINTS": {"high": 20, "medium": 20, "low": 20, "info": 0}},
        "no repeat bonus": {"REPEAT_BONUS": 0.0},
        "repeat bonus x2": {"REPEAT_BONUS": base["REPEAT_BONUS"] * 2},
        "$ per point x0.5": {"DOLLARS_PER_POINT": base["DOLLARS_PER_POINT"] / 2},
        "$ per point x2": {"DOLLARS_PER_POINT": base["DOLLARS_PER_POINT"] * 2},
        "dollars off": {"MAX_DOLLAR_POINTS": 0},
        "dollar cap x2": {"MAX_DOLLAR_POINTS": base["MAX_DOLLAR_POINTS"] * 2},
    }
    ref = top3()
    print("pipeline top 3:", ref)
    cases = risk.build_cases(flags, trips, txns, dollars)
    print("strongest cases:", [(c, s) for c, s in zip(cases.case_id[:4], cases.case_score[:4])])
    same = 0
    for name, change in variants.items():
        result = top3(**change)
        same += result == ref
        print(f"{name:22s} {'same' if result == ref else 'CHANGED: ' + ', '.join(result)}")
    print(f"top 3 unchanged, same order, in {same} of {len(variants)} variants")


if __name__ == "__main__":
    main()
