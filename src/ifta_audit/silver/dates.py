from __future__ import annotations

import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _safe(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _year(y: str) -> int:
    return int(y) + 2000 if len(y) == 2 else int(y)


def date_candidates(text: str) -> dict[str, date]:
    """Possible readings of a date string, keyed by how it was read.

    Unambiguous formats return one entry. Numeric dd/mm vs mm/dd forms return both
    'day_first' and 'month_first' when both are valid calendar dates.
    """
    t = re.sub(r"\s+", " ", text.strip())

    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    if m:
        d = _safe(int(m[1]), int(m[2]), int(m[3]))
        return {"iso": d} if d else {}

    m = re.fullmatch(r"([A-Za-z]{3})[a-z]*\.?[ -](\d{1,2}),?[ -](\d{2,4})", t)
    if m and m[1].lower() in MONTHS:
        d = _safe(_year(m[3]), MONTHS[m[1].lower()], int(m[2]))
        return {"month_name": d} if d else {}

    m = re.fullmatch(r"(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ -](\d{2,4})", t)
    if m and m[2].lower() in MONTHS:
        d = _safe(_year(m[3]), MONTHS[m[2].lower()], int(m[1]))
        return {"month_name": d} if d else {}

    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", t)
    if m:
        a, b, y = int(m[1]), int(m[2]), _year(m[3])
        out = {}
        if (d := _safe(y, b, a)):
            out["day_first"] = d
        if (d := _safe(y, a, b)):
            out["month_first"] = d
        if len(out) == 2 and out["day_first"] == out["month_first"]:
            return {"day_first": out["day_first"]}
        return out

    return {}
