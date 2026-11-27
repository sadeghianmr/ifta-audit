import json
from pathlib import Path

from ifta_audit.silver.receipts import parse_receipt

SAVED = Path(__file__).resolve().parents[1] / "data" / "bronze" / "textract" / "fuel_invoices"


def parsed(image):
    payload = json.loads((SAVED / f"{image}.analyze_expense.json").read_text())
    return parse_receipt(payload, None)


def test_reshaped_postal_code_is_flagged_and_raw_text_kept():
    _, fields, flags = parsed("img01")
    value = next(f for f in fields if f.field == "postal_code")
    assert (value.raw_text, value.value) == ("TBJ 1PB", "T8J 1P8")
    assert [f.field for f in flags if f.code == "POSTAL_CODE_RESHAPED"] == ["postal_code"]


def test_postal_code_with_only_a_missing_space_is_not_flagged():
    _, fields, flags = parsed("img03")
    value = next(f for f in fields if f.field == "postal_code")
    assert (value.raw_text, value.value) == ("M2J3C2", "M2J 3C2")
    assert not [f for f in flags if f.code == "POSTAL_CODE_RESHAPED"]
