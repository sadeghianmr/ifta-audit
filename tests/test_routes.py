from ifta_audit.gold.features import add_route_features
from ifta_audit.gold.reference import haversine


def trip(km_bc, km_ab):
    return {"trip_id": "t1", "trip_date": "2022-05-10", "origin": "Agassiz", "destination": "Hinton",
            "distance_km": 1000, "km_bc": km_bc, "km_ab": km_ab}


def split_flags(t):
    return [f for f in add_route_features([t]) if f.code == "PROVINCE_SPLIT_IMPLAUSIBLE"]


def test_straight_line_distance():
    assert 275 < haversine(53.55, -113.49, 51.05, -114.07) < 285     # Edmonton to Calgary


def test_bc_kilometres_moved_to_alberta_are_flagged_high():
    t = trip(km_bc=200, km_ab=800)
    flags = split_flags(t)
    assert len(flags) == 1 and flags[0].severity == "high"
    assert t["split_direction"] == "BC under-reported"


def test_split_a_real_route_can_explain_is_not_flagged():
    assert split_flags(trip(km_bc=680, km_ab=320)) == []
