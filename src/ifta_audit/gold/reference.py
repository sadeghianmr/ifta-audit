from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from functools import lru_cache

import yaml

from ..config import REPO_ROOT

REF = REPO_ROOT / "reference"
EARTH_KM = 6371.0


@lru_cache
def benchmarks() -> dict:
    with open(REF / "benchmarks.yaml") as f:
        return yaml.safe_load(f)


@lru_cache
def places() -> dict[str, tuple[str, float, float]]:
    with open(REF / "places.csv", newline="") as f:
        return {r["place"]: (r["province"], float(r["lat"]), float(r["lon"])) for r in csv.DictReader(f)}


@lru_cache
def crossings() -> list[tuple[str, set[str], float, float]]:
    with open(REF / "border_crossings.csv", newline="") as f:
        return [(r["name"], set(r["provinces"].split("|")), float(r["lat"]), float(r["lon"])) for r in csv.DictReader(f)]


@lru_cache
def tax_rates() -> dict[tuple[str, str], float]:
    with open(REF / "ifta_tax_rates.csv", newline="") as f:
        return {(r["jurisdiction"], r["quarter"]): float(r["rate_cad_per_litre"]) for r in csv.DictReader(f)}


def haversine(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


@dataclass
class RouteEstimate:
    total_km: float
    by_province: dict[str, float]
    crossings: list[str]


def _factor(prov: str) -> float:
    b = benchmarks()
    return b["road_factor_bc"] if prov == "BC" else b["road_factor"]


def estimate_routes(stops: list[str]) -> list[RouteEstimate]:
    """Plausible road distances through the given stops, split by province.

    Straight-line legs times a road factor. An AB<->BC leg can go through any of the
    border crossings; every combination within `route_alternatives` of the shortest is
    returned, because the log doesn't say which pass the driver used. Legs between other
    provinces only count towards the total.
    """
    p = places()
    if len(stops) < 2 or any(s not in p for s in stops):
        return []
    options = [RouteEstimate(0.0, {}, [])]
    for a, b in zip(stops, stops[1:]):
        (pa, la, oa), (pb, lb, ob) = p[a], p[b]
        if {pa, pb} == {"AB", "BC"}:
            legs = []
            for name, provs, lc, oc in crossings():
                if provs != {"AB", "BC"}:
                    continue
                da = haversine(la, oa, lc, oc) * _factor(pa)
                db = haversine(lc, oc, lb, ob) * _factor(pb)
                legs.append((name, {pa: da, pb: db}, da + db))
        elif pa == pb:
            d = haversine(la, oa, lb, ob) * _factor(pa)
            legs = [(None, {pa: d}, d)]
        else:
            d = haversine(la, oa, lb, ob) * max(_factor(pa), _factor(pb))
            legs = [(None, {}, d)]
        grown = []
        for o in options:
            for name, split, d in legs:
                merged = dict(o.by_province)
                for k, v in split.items():
                    merged[k] = merged.get(k, 0) + v
                grown.append(RouteEstimate(o.total_km + d, merged, o.crossings + ([name] if name else [])))
        options = grown
    shortest = min(o.total_km for o in options)
    keep = [o for o in options if o.total_km <= shortest * benchmarks()["route_alternatives"]]
    return [RouteEstimate(round(o.total_km), {k: round(v) for k, v in o.by_province.items()}, o.crossings)
            for o in sorted(keep, key=lambda o: o.total_km)]


def km_from_route(place: str, stops: list[str]) -> float | None:
    """Shortest distance from a place to the straight segments joining the stops."""
    p = places()
    if place not in p or not stops or any(s not in p for s in stops):
        return None
    _, lat, lon = p[place]
    if len(stops) == 1:
        return haversine(lat, lon, p[stops[0]][1], p[stops[0]][2])
    best = float("inf")
    kx = 111.32 * math.cos(math.radians(lat))
    for a, b in zip(stops, stops[1:]):
        (_, la, oa), (_, lb, ob) = p[a], p[b]
        ax, ay, bx, by = (oa - lon) * kx, (la - lat) * 111.32, (ob - lon) * kx, (lb - lat) * 111.32
        dx, dy = bx - ax, by - ay
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best
