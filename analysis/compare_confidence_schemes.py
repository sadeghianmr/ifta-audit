"""Compare confidence scoring schemes against expected bands.

The expected bands in reference/confidence_review_labels.csv were set by an LLM (large language
model) that read the source document of each record and wrote a reason. Records not listed are clean trip-sheet rows
judged High. The duplicate page is left out because it is excluded from totals anyway.
This is a sanity check on the design, not a calibration: 155 records, one set of expected bands.

Run from the repository root after the silver step: python analysis/compare_confidence_schemes.py
"""
import math
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SILVER = ROOT / "data" / "silver"
ORDER = {"Low": 0, "Medium": 1, "High": 2}
FACTORS = ["conf_extraction", "conf_consistency", "conf_completeness", "conf_reliability"]

CONTRADICTION = {"ODOMETER_DISTANCE_MISMATCH", "ODOMETER_NOT_INCREASING", "JURISDICTION_SPLIT_MISMATCH",
                 "ARITHMETIC_MISMATCH", "TAX_MISMATCH", "CONFLICTING_VALUES"}
UNREADABLE = {"VALUE_UNREADABLE", "DATE_UNPARSEABLE"}


def load() -> pd.DataFrame:
    trips = pd.read_parquet(SILVER / "trips" / "trips.parquet")
    trips = trips[trips["duplicate_of"].isna()].rename(columns={"trip_id": "record_id"})
    trips["missing_key"] = trips[["trip_date", "start_odometer", "end_odometer", "distance_km"]].isna().any(axis=1)
    txns = pd.read_parquet(SILVER / "transactions" / "transactions.parquet").rename(columns={"transaction_id": "record_id"})
    txns["missing_key"] = txns[["txn_date", "litres"]].isna().any(axis=1)
    cols = ["record_id", "source_type", "missing_key", "confidence", *FACTORS]
    df = pd.concat([trips[cols], txns[cols]], ignore_index=True)

    flags = pd.read_parquet(SILVER / "dq_flags" / "dq_flags.parquet")
    codes = flags.groupby("record_id")["code"].apply(set)
    sev = flags[flags.category == "EXT"].groupby("record_id")["severity"].apply(set)
    df["codes"] = df["record_id"].map(codes).apply(lambda x: x if isinstance(x, set) else set())
    df["ext_severity"] = df["record_id"].map(sev).apply(lambda x: x if isinstance(x, set) else set())

    labels = pd.read_csv(ROOT / "reference" / "confidence_review_labels.csv")
    df = df.merge(labels, on="record_id", how="left")
    df["expected_band"] = df["expected_band"].fillna("High")
    df["listed"] = df["reason"].notna()
    return df


def band(score: float) -> str:
    return "High" if score >= 80 else "Medium" if score >= 60 else "Low"


def weighted(w, caps=True, key_cap=False):
    def f(r):
        s = 100 * sum(w[k] * r[k] for k in FACTORS)
        if caps and r["codes"] & CONTRADICTION:
            s = min(s, 79)
        if key_cap and r["missing_key"]:
            s = min(s, 79)
        if caps and r["codes"] & UNREADABLE:
            s = min(s, 50)
        return s
    return f


def weakest_link(r):
    s = 100 * min(r[k] for k in FACTORS)
    return min(s, 50) if r["codes"] & UNREADABLE else s


def geometric(w):
    def f(r):
        s = 100 * math.prod(max(r[k], 0.01) ** w[k] for k in FACTORS)
        if r["codes"] & CONTRADICTION:
            s = min(s, 79)
        return min(s, 50) if r["codes"] & UNREADABLE else s
    return f


def severity_rule(r):
    if r["codes"] & UNREADABLE or "high" in r["ext_severity"]:
        return 40.0
    if "medium" in r["ext_severity"]:
        return 70.0
    return 90.0


CURRENT = dict(zip(FACTORS, [0.35, 0.25, 0.25, 0.15]))
SCHEMES = {
    "A current (35/25/25/15 + caps)": weighted(CURRENT),
    "B equal weights (25 each + caps)": weighted(dict.fromkeys(FACTORS, 0.25)),
    "C extraction-heavy (50/20/20/10 + caps)": weighted(dict(zip(FACTORS, [0.5, 0.2, 0.2, 0.1]))),
    "D consistency-heavy (25/45/20/10 + caps)": weighted(dict(zip(FACTORS, [0.25, 0.45, 0.2, 0.1]))),
    "E completeness-heavy (25/20/40/15 + caps)": weighted(dict(zip(FACTORS, [0.25, 0.2, 0.4, 0.15]))),
    "F weakest link (lowest factor)": weakest_link,
    "G geometric mean (current weights)": geometric(CURRENT),
    "H current weights, no caps": weighted(CURRENT, caps=False),
    "I rule only (worst flag severity)": severity_rule,
    "J current + missing-key-value cap": weighted(CURRENT, key_cap=True),
}


def evaluate(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    exp = df["expected_band"].map(ORDER)
    for name, fn in SCHEMES.items():
        score = df.apply(fn, axis=1)
        pred = score.apply(band).map(ORDER)
        recall = {b: (pred[exp == v] == v).mean() for b, v in ORDER.items()}
        hard = df["listed"]
        rows.append({
            "scheme": name,
            "agree_all": (pred == exp).mean(),
            "agree_listed": (pred[hard] == exp[hard]).mean(),
            "recall_low": recall["Low"],
            "recall_medium": recall["Medium"],
            "recall_high": recall["High"],
            "macro_recall": sum(recall.values()) / 3,
            "severe_misses": int(((pred - exp).abs() == 2).sum()),
            "spearman": score.rank().corr(exp.rank()),
        })
    return pd.DataFrame(rows).set_index("scheme")


if __name__ == "__main__":
    df = load()
    print(f"{len(df)} records, {df['listed'].sum()} individually labelled; expected bands: "
          f"{df['expected_band'].value_counts().to_dict()}")
    pd.set_option("display.width", 200)
    print(evaluate(df).round(3).sort_values("macro_recall", ascending=False).to_string())
