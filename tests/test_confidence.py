from ifta_audit.silver.confidence import score_records
from ifta_audit.silver.model import Flag


def receipt(**changes):
    t = {"transaction_id": "r1", "source_type": "receipt_image", "txn_date": "2022-08-10",
         "vendor_name": "UFA", "vendor_address": "Hanna AB", "litres": 266.2, "fuel_type": "diesel",
         "price_per_litre": 1.5, "total": 399.3, "gst": 19.01, "vehicle_id": "T1", "purchaser": "Carrier Ltd"}
    t.update(changes)
    return t


def scored(t, *codes):
    flags = [Flag(t["transaction_id"], code, "EXT", "medium", "test") for code in codes]
    score_records([], [t], [], flags)
    return t


def test_complete_consistent_receipt_is_high():
    assert scored(receipt())["confidence_band"] == "High"


def test_failed_arithmetic_can_not_be_high():
    t = scored(receipt(), "ARITHMETIC_MISMATCH")
    assert t["confidence"] <= 79
    assert "fails: litres x price vs total" in t["confidence_reasons"]


def test_missing_key_value_can_not_be_high():
    t = scored(receipt(litres=None))
    assert t["confidence"] <= 79
    assert "litres" in t["confidence_reasons"]


def test_unreadable_value_is_low():
    t = scored(receipt(), "VALUE_UNREADABLE")
    assert t["confidence"] <= 50
    assert t["confidence_band"] == "Low"
