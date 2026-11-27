from ifta_audit.gold.features import one_digit_misread
from ifta_audit.silver.places import match_place


def test_date_with_a_common_ocr_misread_still_matches():
    assert one_digit_misread("2022-08-18", "2022-08-10")     # receipt #1: 0 read as 8


def test_other_one_digit_differences_do_not_match():
    assert not one_digit_misread("2022-08-18", "2022-08-12")


def test_two_different_digits_do_not_match():
    assert not one_digit_misread("2022-08-18", "2022-03-10")


def test_misspelled_town_resolves():
    m = match_place("Lankey")
    assert m.place == "Langley" and m.province == "BC"


def test_stated_province_is_kept():
    assert match_place("Red Deer, AB").stated_province == "AB"


def test_unknown_text_is_not_forced_onto_a_place():
    assert match_place("F1").place is None
