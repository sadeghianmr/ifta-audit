"""Tax for the Log 2 truck under three readings of the evidence, by quarter and province.

1. As logged: the trip sheets' own fuel economy, with credit for the fuel they record.
2. Credits disallowed: the same, with no credit, because no receipt supports the fuel.
3. IFTA default: 4.0 mpg (1.70 km/L) and no credit, as a jurisdiction may assess when records
   are inadequate.

Also shows what the one unreadable fuel entry (463 or 963 L) would change. Reads the gold tables
only; writes nothing. Run after the pipeline: python analysis/ifta_scenarios.py
"""
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ifta_audit.gold.reference import tax_rates  # noqa: E402

DEFAULT_KM_PER_L = 4.0 * 1.609344 / 3.785411    # 4.0 mpg
OVERWRITTEN = "distance_log_2#p2:r03"           # AB fuel overwritten by hand: 463 or 963 L


def load() -> pd.DataFrame:
    sql = (f"select * from read_parquet('{ROOT}/data/gold/trips/**/*.parquet', hive_partitioning=true, "
           "union_by_name=true) where source_type = 'scanned_form' and quarter is not null")
    t = duckdb.sql(sql).df()
    for c in ["km_ab", "km_bc", "fuel_ab", "fuel_bc"]:
        t[c] = t[c].fillna(0)
    return t


def scenarios(t: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for q, g in t.groupby("quarter"):
        km, fuel = g.distance_km.sum(), g.fuel_ab.sum() + g.fuel_bc.sum()
        l_per_km = fuel / km
        for prov in ["ab", "bc"]:
            rate = tax_rates().get((prov.upper(), q), 0.0)
            km_p, bought = g[f"km_{prov}"].sum(), g[f"fuel_{prov}"].sum()
            logged = (km_p * l_per_km - bought) * rate
            rows.append({"quarter": q, "province": prov.upper(), "km": km_p, "litres_bought": bought,
                         "rate": rate, "as_logged": round(logged, 2),
                         "credits_disallowed": round(km_p * l_per_km * rate, 2),
                         "ifta_default_4mpg": round(km_p / DEFAULT_KM_PER_L * rate, 2)})
    return pd.DataFrame(rows)


def main() -> None:
    t = load()
    s = scenarios(t)
    pd.set_option("display.width", 160)
    print(s.to_string(index=False))
    tot = s[["as_logged", "credits_disallowed", "ifta_default_4mpg"]].sum().round(2)
    print("\ntotal:", tot.to_dict())
    print("change vs as logged:", (tot - tot.as_logged).round(2).to_dict())
    km_split = t.km_ab.sum() + t.km_bc.sum()
    print(f"km on the sheets {t.distance_km.sum():,.0f}; km assigned to AB or BC {km_split:,.0f}")
    base_bc = s[(s.quarter == "2022Q2") & (s.province == "BC")].as_logged.iloc[0]
    for litres in (463, 963):
        alt = t.copy()
        alt.loc[alt.trip_id == OVERWRITTEN, "fuel_ab"] = litres
        a = scenarios(alt)
        bc = a[(a.quarter == "2022Q2") & (a.province == "BC")].as_logged.iloc[0]
        print(f"overwritten entry read as {litres} L: 2022Q2 BC tax as logged changes by {bc - base_bc:+.2f}")


if __name__ == "__main__":
    main()
