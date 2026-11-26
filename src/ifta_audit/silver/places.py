from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import lru_cache

from rapidfuzz import fuzz

from ..config import REPO_ROOT

MATCH_THRESHOLD = 75
AMBIGUITY_MARGIN = 3
PROVINCES = {"AB", "BC", "SK", "MB", "ON", "QC", "YT", "NT", "NU", "NS", "NB", "PE", "NL"}


@dataclass
class PlaceMatch:
    raw: str
    place: str | None
    province: str | None
    stated_province: str | None
    score: float
    exact: bool
    alternatives: list[str]


@lru_cache
def gazetteer() -> list[tuple[str, str, str]]:
    """(lookup key, canonical name, province) for every name and alias."""
    rows = []
    with open(REPO_ROOT / "reference" / "places.csv", newline="") as f:
        for r in csv.DictReader(f):
            for name in [r["place"], *filter(None, r["aliases"].split(";"))]:
                rows.append((_key(name), r["place"], r["province"]))
    return rows


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace(".", "").strip())


def split_province(text: str) -> tuple[str, str | None]:
    m = re.match(r"^(.*?)[,\s]+([A-Za-z]{2})\.?$", text.strip())
    if m and m.group(2).upper() in PROVINCES:
        return m.group(1).strip(), m.group(2).upper()
    return text.strip(), None


def match_place(raw: str, prefer: set[str] | None = None) -> PlaceMatch:
    name, stated = split_province(raw)
    key = _key(name)

    scored = {}
    for lookup, place, prov in gazetteer():
        score = 100.0 if lookup == key else fuzz.ratio(key, lookup)
        if score > scored.get((place, prov), 0):
            scored[(place, prov)] = score
    ranked = sorted(scored.items(), key=lambda kv: -kv[1])
    (best, best_score), runner_up = ranked[0], ranked[1:2]

    close = [p for p, s in ranked if best_score - s <= AMBIGUITY_MARGIN and p != best]
    if close and prefer:
        # several names fit almost equally; take the one in a province the record mentions
        in_pref = [p for p in [best, *close] if p[1] in prefer]
        if in_pref:
            best = in_pref[0]
            best_score = scored[best]

    if best_score < MATCH_THRESHOLD:
        return PlaceMatch(raw, None, None, stated, best_score, False, [])
    return PlaceMatch(
        raw=raw,
        place=best[0],
        province=best[1],
        stated_province=stated,
        score=round(best_score, 1),
        exact=best_score == 100.0 and raw == raw.strip(),
        alternatives=[f"{p} {v}" for p, v in close if p != best],
    )
