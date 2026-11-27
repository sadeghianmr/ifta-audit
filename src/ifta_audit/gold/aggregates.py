from __future__ import annotations

import pandas as pd

from .reference import tax_rates


def trends(trips: pd.DataFrame) -> pd.DataFrame:
    """Daily, weekly and monthly distance and fuel for the trip-sheet vehicle."""
    s = trips[(trips.source_type == "scanned_form") & trips.trip_date.notna()].copy()
    if s.empty:
        return pd.DataFrame(columns=["source_doc", "grain", "period", "trips", "km", "km_bc", "fuel_ab", "fuel_bc",
                                     "fuel", "l_per_100km", "bc_share_km", "bc_share_fuel"])
    s["day"] = pd.to_datetime(s.trip_date)
    s["fuel_bc"] = s["fuel_bc"].fillna(0)
    s["fuel_ab"] = s["fuel_ab"].fillna(0)
    out = []
    for grain, key in [("day", s.day.dt.strftime("%Y-%m-%d")),
                       ("week", s.day.dt.strftime("%G-W%V")),
                       ("month", s.day.dt.strftime("%Y-%m"))]:
        g = s.groupby([s.source_doc, key]).agg(
            trips=("trip_id", "size"), km=("distance_km", "sum"), km_bc=("km_bc", "sum"),
            fuel_ab=("fuel_ab", "sum"), fuel_bc=("fuel_bc", "sum")).reset_index()
        g.columns = ["source_doc", "period", *g.columns[2:]]
        g.insert(1, "grain", grain)
        out.append(g)
    t = pd.concat(out, ignore_index=True)
    t["fuel"] = t.fuel_ab + t.fuel_bc
    t["l_per_100km"] = (t.fuel / t.km * 100).round(1)
    t["bc_share_km"] = (t.km_bc / t.km).round(3)
    t["bc_share_fuel"] = (t.fuel_bc / t.fuel).where(t.fuel > 0).round(3)
    return t


def ifta_quarters(trips: pd.DataFrame) -> pd.DataFrame:
    """Rebuild the quarterly IFTA return for the trip-sheet vehicle, as logged and as estimated.

    Fuel used in a province = km there x the quarter's fleet L/km. Tax owed = (used - bought
    there) x rate. 'Estimated' swaps the logged split for the realistic-route split on trips
    flagged PROVINCE_SPLIT_IMPLAUSIBLE; everything else is as logged.
    """
    s = trips[(trips.source_type == "scanned_form") & trips.quarter.notna()].copy()
    if s.empty:
        return pd.DataFrame(columns=["source_doc", "quarter", "trips", "km", "fuel_l", "l_per_100km", "rate_ab",
                                     "rate_bc", "fuel_bought_ab", "fuel_bought_bc", "km_bc_logged", "tax_bc_logged",
                                     "tax_ab_logged", "km_bc_est", "tax_bc_est", "tax_ab_est", "bc_tax_understated",
                                     "net_tax_understated"])
    for c in ["km_ab", "km_bc", "fuel_ab", "fuel_bc"]:
        s[c] = s[c].fillna(0)
    flagged = s["split_flagged"].fillna(False).astype(bool)
    s["km_bc_est"] = s.km_bc.where(~flagged, s.est_km_bc)
    s["km_ab_est"] = s.km_ab.where(~flagged, s.distance_km - s.est_km_bc)
    rows = []
    for (doc, q), g in s.groupby(["source_doc", "quarter"]):
        km, fuel = g.distance_km.sum(), g.fuel_ab.sum() + g.fuel_bc.sum()
        l_per_km = fuel / km
        rate_ab, rate_bc = tax_rates().get(("AB", q), 0.0), tax_rates().get(("BC", q), 0.0)
        row = {"source_doc": doc, "quarter": q, "trips": len(g), "km": km, "fuel_l": fuel,
               "l_per_100km": round(l_per_km * 100, 1), "rate_ab": rate_ab, "rate_bc": rate_bc,
               "fuel_bought_ab": g.fuel_ab.sum(), "fuel_bought_bc": g.fuel_bc.sum()}
        for label, kab, kbc in [("logged", g.km_ab.sum(), g.km_bc.sum()), ("est", g.km_ab_est.sum(), g.km_bc_est.sum())]:
            used_ab, used_bc = kab * l_per_km, kbc * l_per_km
            row[f"km_bc_{label}"] = kbc
            row[f"tax_bc_{label}"] = round((used_bc - g.fuel_bc.sum()) * rate_bc, 2)
            row[f"tax_ab_{label}"] = round((used_ab - g.fuel_ab.sum()) * rate_ab, 2)
        row["bc_tax_understated"] = round(row["tax_bc_est"] - row["tax_bc_logged"], 2)
        row["net_tax_understated"] = round(row["tax_bc_est"] + row["tax_ab_est"]
                                           - row["tax_bc_logged"] - row["tax_ab_logged"], 2)
        rows.append(row)
    return pd.DataFrame(rows)
