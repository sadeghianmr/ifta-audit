"""Statistical and machine-learning anomaly detection on the trip-sheet vehicle.

Rules (features.py) catch what can be stated as a rule. This module looks for what can't:
trips that are unusual compared with the same route on other days (robust z-scores), and
trips that are unusual overall across several features at once (Isolation Forest). Both
only point an auditor at a trip; neither is evidence on its own.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile

import numpy as np
import pandas as pd

from ..config import REPO_ROOT
from ..silver.model import Flag
from .features import stops_of
from .reference import benchmarks

ROBUST_Z = 3.5
IF_FEATURES = ["distance_km", "bc_share", "km_vs_est", "split_gap_share", "fuel_litres",
               "fuel_per_km_since_fill", "km_that_day", "route_z_distance", "route_z_bc_share"]
IF_PARAMS = {"n_estimators": 300, "contamination": 0.05, "random_state": 42}
LOF_NEIGHBOURS = 15
CLUSTER_FEATURES = ["distance_km", "bc_share"]   # how far and where: the behaviour IFTA cares about
MIN_CLUSTER_SIZE = 5
SILHOUETTE_SLACK = 0.01


def robust_z(values: pd.Series) -> pd.Series:
    med = values.median()
    mad = (values - med).abs().median()
    if mad == 0:
        spread = (values - med).abs().mean()
        return (values - med) / spread * 0.6745 if spread else values * 0
    return 0.6745 * (values - med) / mad


def route_outliers(trips: pd.DataFrame) -> list[Flag]:
    """Same route, different days: flag trips far from the route's own median."""
    flags = []
    t = trips
    t["route_key"] = t.apply(lambda r: " > ".join(stops_of(r)), axis=1)
    t["bc_share"] = (t.km_bc.fillna(0) / t.distance_km).where(t.distance_km > 0)
    t["route_z_distance"] = 0.0
    t["route_z_bc_share"] = 0.0
    for key, g in t.groupby("route_key"):
        if len(g) < 4:
            continue
        t.loc[g.index, "route_z_distance"] = robust_z(g.distance_km)
        if g.bc_share.notna().all():
            t.loc[g.index, "route_z_bc_share"] = robust_z(g.bc_share)
        med_km, med_bc = g.distance_km.median(), g.km_bc.fillna(0).median()
        for i, r in g.iterrows():
            z = t.at[i, "route_z_distance"]
            if abs(z) > ROBUST_Z and abs(r.distance_km - med_km) > 0.15 * med_km:
                flags.append(Flag(r.trip_id, "ROUTE_STAT_OUTLIER", "BUS", "low",
                                  f"{key}: logged {r.distance_km:,.0f} km; the same route is usually {med_km:,.0f} km "
                                  f"(median of {len(g)} trips, robust z {z:+.1f}).", "distance_km", None, "L2-12"))
            zb = t.at[i, "route_z_bc_share"]
            if abs(zb) > ROBUST_Z and abs((r.km_bc or 0) - med_bc) > 50:
                flags.append(Flag(r.trip_id, "ROUTE_STAT_OUTLIER", "BUS", "low",
                                  f"{key}: {r.km_bc or 0:,.0f} km logged in BC; the same route usually has {med_bc:,.0f} km "
                                  f"in BC (median of {len(g)} trips, robust z {zb:+.1f}).", "km_bc", None, "L2-09"))
    return flags


def monthly_economy(trends: pd.DataFrame) -> list[Flag]:
    """Monthly L/100 km against the NRCan B-train benchmark: deviations matter, not the level."""
    b = benchmarks()
    lo = b["btrain_l_per_100km"] - b["seasonal_swing_l_per_100km"]
    hi = b["btrain_l_per_100km"] + b["seasonal_swing_l_per_100km"]
    flags = []
    for r in trends[trends.grain == "month"].itertuples():
        rid = f"{r.source_doc}:{r.period}"
        if lo <= r.l_per_100km <= hi:
            continue
        flags.append(Flag(rid, "FUEL_ECONOMY_OUT_OF_RANGE", "BUS", "medium",
                          f"{r.period}: {r.l_per_100km} L/100 km, outside the {lo:.1f} to {hi:.1f} range expected for "
                          f"a B-train (NRCan {b['btrain_l_per_100km']} +- {b['seasonal_swing_l_per_100km']} seasonal). "
                          + ("Too little fuel for the distance: fuel entries missing or kilometres inflated."
                             if r.l_per_100km < lo else "More fuel than the distance needs: possible inflated purchases."),
                          None, None, "L2-15"))
    return flags


def ml_detection(trips: pd.DataFrame, run_id: str) -> tuple[list[Flag], pd.DataFrame]:
    """Three unsupervised models, each with a different idea of 'unusual', and a vote.

    Isolation Forest: how few random splits isolate the trip.
    Local Outlier Factor: how sparse the trip's neighbourhood is compared with its neighbours'.
    K-means: trips grouped by fuel and distance behaviour; distance to the group's centre.
    A trip is reported only when at least two of the three agree.
    """
    from sklearn.cluster import KMeans
    from sklearn.ensemble import IsolationForest
    from sklearn.metrics import silhouette_score
    from sklearn.neighbors import LocalOutlierFactor
    from sklearn.preprocessing import RobustScaler

    t = trips
    t["split_gap_share"] = (t.bc_km_diff.fillna(0).abs() / t.distance_km).fillna(0)
    t["fuel_per_km_since_fill"] = (t.fuel_litres.fillna(0) / t.km_since_last_fill).where(t.fuel_litres > 0).fillna(0)
    X = t[IF_FEATURES].astype(float).fillna({"km_vs_est": 1.0}).fillna(0.0)
    Xs = RobustScaler().fit_transform(X)
    share = IF_PARAMS["contamination"]

    forest = IsolationForest(**IF_PARAMS).fit(Xs)
    raw = -forest.score_samples(Xs)
    t["if_score"] = (raw - raw.min()) / (raw.max() - raw.min())
    t["if_outlier"] = forest.predict(Xs) == -1

    lof = LocalOutlierFactor(n_neighbors=LOF_NEIGHBOURS, contamination=share)
    t["lof_outlier"] = lof.fit_predict(Xs) == -1
    lof_raw = -lof.negative_outlier_factor_
    t["lof_score"] = (lof_raw - lof_raw.min()) / (lof_raw.max() - lof_raw.min())

    Xb = RobustScaler().fit_transform(t[CLUSTER_FEATURES].astype(float).fillna(0.0))
    # simplest grouping within a whisker of the best silhouette, with no tiny groups
    scores = {}
    for k in range(3, 7):
        labels = KMeans(n_clusters=k, n_init=20, random_state=42).fit_predict(Xb)
        if np.bincount(labels).min() >= MIN_CLUSTER_SIZE:
            scores[k] = silhouette_score(Xb, labels)
    top = max(scores.values())
    best_k = min(k for k, v in scores.items() if v >= top - SILHOUETTE_SLACK)
    best_sil = scores[best_k]
    km = KMeans(n_clusters=best_k, n_init=20, random_state=42).fit(Xb)
    t["cluster"] = km.labels_
    dist = np.linalg.norm(Xb - km.cluster_centers_[km.labels_], axis=1)
    t["cluster_distance"] = dist
    t["kmeans_outlier"] = dist >= np.quantile(dist, 1 - share)

    t["ml_votes"] = t[["if_outlier", "lof_outlier", "kmeans_outlier"]].sum(axis=1)
    t["anomaly_score"] = t["if_score"]
    t["anomaly_outlier"] = t["ml_votes"] >= 2

    clusters = (t.groupby("cluster")
                 .agg(trips=("trip_id", "size"), median_km=("distance_km", "median"),
                      median_bc_share=("bc_share", "median"), median_fill_l=("fuel_litres", "median"),
                      outliers=("kmeans_outlier", "sum"))
                 .reset_index())
    clusters["label"] = clusters.apply(_cluster_label, axis=1)
    t["cluster_label"] = t.cluster.map(dict(zip(clusters.cluster, clusters.label)))

    flags = []
    for pos, (i, r) in enumerate(t.iterrows()):
        if not r.anomaly_outlier:
            continue
        top = np.argsort(-np.abs(Xs[pos]))[:2]
        why = ", ".join(f"{IF_FEATURES[k].replace('_', ' ')} {X.iloc[pos, k]:,.2f}" for k in top)
        models = [n for n, c in [("Isolation Forest", "if_outlier"), ("LOF", "lof_outlier"),
                                 ("k-means distance", "kmeans_outlier")] if r[c]]
        flags.append(Flag(r.trip_id, "ML_ANOMALY", "BUS", "low",
                          f"{len(models)} of 3 models rank this trip among the {share:.0%} most unusual "
                          f"({', '.join(models)}); it stands out mainly on {why}. "
                          f"Behaviour group: {r.cluster_label}. A pointer for review, not a finding.",
                          None, None, None))
    _log_mlflow(t, X, run_id, clusters, best_k, best_sil)
    return flags, clusters


def _cluster_label(r) -> str:
    share = r.median_bc_share
    where = ("BC only" if share >= 0.9 else "AB-BC cross-border" if share >= 0.2
             else "mostly Alberta" if share > 0 else "Alberta only")
    length = "long haul" if r.median_km >= 900 else "regional" if r.median_km >= 400 else "local"
    return f"{where}, {length}"


def _log_mlflow(t: pd.DataFrame, X: pd.DataFrame, run_id: str, clusters: pd.DataFrame, k: int,
                silhouette: float) -> None:
    try:
        import mlflow
    except ImportError:
        print("mlflow: not installed, run not logged (pip install mlflow)")
        return
    uri = os.getenv("MLFLOW_TRACKING_URI") or f"sqlite:///{REPO_ROOT / 'mlflow.db'}"
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment("ifta-audit-anomaly")
    with mlflow.start_run(run_name=f"anomaly-{run_id}"):
        mlflow.set_tags({"pipeline_run_id": run_id, "git_commit": _git_commit(),
                         "input_fingerprint": hashlib.sha256(X.to_csv(index=False).encode()).hexdigest()[:16]})
        mlflow.log_params({**{f"if_{k_}": v for k_, v in IF_PARAMS.items()}, "lof_neighbours": LOF_NEIGHBOURS,
                           "kmeans_k": k, "features": ",".join(IF_FEATURES), "scaler": "RobustScaler", "rows": len(X)})
        mlflow.log_metrics({
            "if_outliers": int(t.if_outlier.sum()), "lof_outliers": int(t.lof_outlier.sum()),
            "kmeans_outliers": int(t.kmeans_outlier.sum()), "consensus_outliers": int(t.anomaly_outlier.sum()),
            "consensus_also_rule_flagged": int((t.anomaly_outlier & t.rule_flagged).sum()),
            "kmeans_silhouette": float(silhouette),
        })
        cols = ["trip_id", "trip_date", "route_key", "distance_km", "km_bc", "cluster_label", "if_score", "lof_score",
                "cluster_distance", "ml_votes", "anomaly_outlier", "rule_flagged"]
        with tempfile.TemporaryDirectory() as tmp:
            scores = t[cols].sort_values(["ml_votes", "if_score"], ascending=False)
            scores[scores.anomaly_outlier].to_csv(f"{tmp}/flagged_trips.csv", index=False)
            scores.to_csv(f"{tmp}/all_trip_scores.csv", index=False)
            clusters.to_csv(f"{tmp}/behaviour_groups.csv", index=False)
            mlflow.log_artifacts(tmp)
        print(f"mlflow: logged run {mlflow.active_run().info.run_id[:8]} to {uri}")


def _git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True)
        return out.stdout.strip() or "unknown"
    except OSError:
        return "unknown"
