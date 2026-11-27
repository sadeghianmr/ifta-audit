"""Textract AnalyzeExpense output to silver fuel transactions.

Each field is looked for in Textract's named fields first, then in the raw text lines.
Every reading found is kept in field_values; the one used is marked selected, and any
disagreement between readings is flagged rather than silently settled.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .dates import date_candidates
from .model import FieldValue, Flag
from .places import PROVINCES, match_place

FUEL_WORDS = {
    "diesel": "diesel", "regular": "gasoline", "unleaded": "gasoline", "unloaded": "gasoline",
    "bronze": "gasoline", "plus": "gasoline", "ereg": "gasoline", "premium": "gasoline",
    "supreme": "gasoline", "silver": "gasoline",
}
PROVINCE_NAMES = {"alberta": "AB", "british columbia": "BC", "ontario": "ON", "manitoba": "MB",
                  "saskatchewan": "SK", "quebec": "QC"}
MIN_LITRES = 5.0        # anything smaller is a price per litre misread as a quantity


@dataclass
class Reading:
    field: str
    raw: str
    value: object
    confidence: float | None
    location: str
    method: str


def _loc(geometry: dict | None, page: int = 1) -> str:
    if not geometry:
        return f"p{page}"
    b = geometry["BoundingBox"]
    return f"p{page} bbox={b['Left']:.3f},{b['Top']:.3f},{b['Width']:.3f},{b['Height']:.3f}"


def money(text: str) -> float | None:
    m = re.search(r"-?\$?\s*(\d{1,3}(?:,\d{3})*\.\d{2})(?!\d)", text)
    return float(m.group(1).replace(",", "")) if m else None


def number(text: str, decimals: str = "2,3") -> float | None:
    m = re.search(rf"(\d{{1,4}}(?:,\d{{3}})*\.\d{{{decimals}}})(?!\d)", text)
    return float(m.group(1).replace(",", "")) if m else None


def fuel_type(text: str) -> tuple[str, str] | None:
    for word in re.findall(r"[A-Za-z]+", text):
        if word.lower() in FUEL_WORDS:
            return word, FUEL_WORDS[word.lower()]
    return None


class ExpenseDoc:
    def __init__(self, response: dict):
        self.doc = response["ExpenseDocuments"][0]
        self.summary = [
            (sf["Type"]["Text"], (sf.get("LabelDetection") or {}).get("Text", ""),
             sf.get("ValueDetection") or {}, sf.get("PageNumber", 1))
            for sf in self.doc["SummaryFields"]
        ]
        self.items = [
            {f["Type"]["Text"]: f.get("ValueDetection") or {} for f in li["LineItemExpenseFields"]}
            for g in self.doc.get("LineItemGroups", []) for li in g["LineItems"]
        ]
        self.lines = [b for b in self.doc.get("Blocks", []) if b["BlockType"] == "LINE"]
        self.text = "\n".join(b["Text"] for b in self.lines)

    def summary_values(self, types: set[str], label: str | None = None):
        for t, lab, v, page in self.summary:
            if t in types and v.get("Text") and (label is None or re.search(label, lab, re.I)):
                yield lab, v, page

    def line_after(self, label_pattern: str):
        """Value printed on the line after a label line, e.g. 'LITRES' then '29.230'."""
        for i, b in enumerate(self.lines[:-1]):
            if re.fullmatch(label_pattern, b["Text"].strip(), re.I):
                yield self.lines[i + 1]


def _readings_receipt(x: ExpenseDoc) -> dict[str, list[Reading]]:
    r: dict[str, list[Reading]] = {}

    def add(field, raw, value, conf, loc, method):
        if value is not None and value != "":
            r.setdefault(field, []).append(Reading(field, raw, value, conf, loc, method))

    for lab, v, pg in x.summary_values({"VENDOR_NAME"}):
        add("vendor_name", v["Text"], " ".join(v["Text"].replace("-", " ").split()), v.get("Confidence"),
            _loc(v.get("Geometry"), pg), "expense:summary:VENDOR_NAME")
    for lab, v, pg in x.summary_values({"VENDOR_ADDRESS", "ADDRESS"}):
        add("vendor_address", v["Text"], ", ".join(v["Text"].split("\n")), v.get("Confidence"),
            _loc(v.get("Geometry"), pg), "expense:summary:VENDOR_ADDRESS")
    for lab, v, pg in x.summary_values({"CITY"}):
        add("city", v["Text"], v["Text"].split("\n")[0].strip(" ,."), v.get("Confidence"),
            _loc(v.get("Geometry"), pg), "expense:summary:CITY")
    for lab, v, pg in x.summary_values({"VENDOR_PHONE"}):
        digits = re.sub(r"\D", "", v["Text"])
        phone = digits if len(digits) == 10 else digits[1:] if len(digits) == 11 and digits[0] == "1" \
            else digits[:10] if len(digits) == 11 else None
        add("phone", v["Text"], phone, v.get("Confidence"),
            _loc(v.get("Geometry"), pg), "expense:summary:VENDOR_PHONE")
    for lab, v, pg in x.summary_values({"INVOICE_RECEIPT_DATE"}):
        add("txn_date", v["Text"], v["Text"], v.get("Confidence"), _loc(v.get("Geometry"), pg),
            "expense:summary:INVOICE_RECEIPT_DATE")
    for lab, v, pg in x.summary_values({"INVOICE_RECEIPT_ID"}):
        add("receipt_number", v["Text"], v["Text"].strip(), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            "expense:summary:INVOICE_RECEIPT_ID")
    for lab, v, pg in x.summary_values({"OTHER"}, r"TRANS|TRAN\b"):
        add("receipt_number", v["Text"], v["Text"].strip(), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            f"expense:summary:OTHER[{lab}]")
    for lab, v, pg in x.summary_values({"OTHER"}, r"TIME"):
        add("txn_time", v["Text"], v["Text"].replace(" ", ""), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            f"expense:summary:OTHER[{lab}]")
    if "txn_time" not in r:
        for b in x.lines:
            m = re.search(r"(?<![\d-])(\d{1,2}):\s?(\d{2})(?::(\d{2}))?\s*(AM|PM)?\b", b["Text"], re.I)
            if m and not re.search(r"\(\d{3}\)", b["Text"]):
                h = int(m[1]) % 12 + (12 if (m[4] or "").upper() == "PM" else 0) if m[4] else int(m[1])
                add("txn_time", b["Text"], f"{h:02d}:{m[2]}" + (f":{m[3]}" if m[3] else ""), b["Confidence"],
                    _loc(b.get("Geometry")), "expense:text_line")
                break
    for lab, v, pg in x.summary_values({"RECEIVER_NAME"}):
        add("purchaser", v["Text"], v["Text"].strip(), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            "expense:summary:RECEIVER_NAME")
    for lab, v, pg in x.summary_values({"OTHER"}, r"VEHICLE|UNIT"):
        add("vehicle_id", v["Text"], v["Text"].strip(), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            f"expense:summary:OTHER[{lab}]")

    for lab, v, pg in x.summary_values({"OTHER"}, r"PRODUCT|GRADE|^i:$"):
        if (ft := fuel_type(v["Text"])):
            add("fuel_product", v["Text"], ft[0].upper(), v.get("Confidence"), _loc(v.get("Geometry"), pg),
                f"expense:summary:OTHER[{lab}]")
    for item in x.items:
        if "ITEM" in item and (ft := fuel_type(item["ITEM"].get("Text", ""))):
            add("fuel_product", item["ITEM"]["Text"], ft[0].upper(), item["ITEM"].get("Confidence"),
                _loc(item["ITEM"].get("Geometry")), "expense:line_item:ITEM")
    for b in x.lines:
        if (ft := fuel_type(b["Text"])):
            add("fuel_product", b["Text"], ft[0].upper(), b["Confidence"], _loc(b.get("Geometry")), "expense:text_line")
            break

    for lab, v, pg in x.summary_values({"OTHER"}, r"^(?!.*PRICE).*(LIT|ITRES)"):
        add("litres", v["Text"], number(v["Text"]), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            f"expense:summary:OTHER[{lab}]")
    for item in x.items:
        q = item.get("QUANTITY")
        if q and (n := number(q.get("Text", ""))) is not None:
            add("litres", q["Text"], n, q.get("Confidence"), _loc(q.get("Geometry")), "expense:line_item:QUANTITY")
        up = item.get("UNIT_PRICE")
        if up and (n := number(up.get("Text", ""), "3,4")) is not None:
            add("price_per_litre", up["Text"], n, up.get("Confidence"), _loc(up.get("Geometry")),
                "expense:line_item:UNIT_PRICE")
    for b in x.line_after(r"LIT(RE|ER)S?:?"):
        add("litres", b["Text"], number(b["Text"]), b["Confidence"], _loc(b.get("Geometry")), "expense:text_after_label")
    for b in x.lines:
        m = re.search(r"(?:^L\s+|\b)(\d{1,4}\.\d{3})\s*L\b|^L\s+(\d{1,4}\.\d{3})$", b["Text"])
        if m:
            add("litres", b["Text"], float(m.group(1) or m.group(2)), b["Confidence"], _loc(b.get("Geometry")),
                "expense:text_line")
        m = re.search(r"\$?\s?(\d\.\d{3})\s*/\s*L\b", b["Text"])
        if m:
            add("price_per_litre", b["Text"], float(m.group(1)), b["Confidence"], _loc(b.get("Geometry")),
                "expense:text_line")

    for i, b in enumerate(x.lines):
        if re.search(r"\(L\)", b["Text"]):
            got_litres = False
            for nb in x.lines[i + 1:i + 8]:
                n = number(nb["Text"], "3")
                if n is None:
                    continue
                if n >= MIN_LITRES and not got_litres:
                    add("litres", nb["Text"], n, nb["Confidence"], _loc(nb.get("Geometry")), "expense:text_column")
                    got_litres = True
                elif 0.5 <= n <= 3.0:
                    add("price_per_litre", nb["Text"], n, nb["Confidence"], _loc(nb.get("Geometry")),
                        "expense:text_column")
            break
    for lab, v, pg in x.summary_values({"OTHER"}, r"PRICE\s*/\s*(L|G)|PRICE/LITRE"):
        add("price_per_litre", v["Text"], number(v["Text"], "3,4"), v.get("Confidence"),
            _loc(v.get("Geometry"), pg), f"expense:summary:OTHER[{lab}]")
    for b in x.line_after(r"PRICE\s*/\s*[LG]:?"):
        add("price_per_litre", b["Text"], number(b["Text"], "3,4"), b["Confidence"], _loc(b.get("Geometry")),
            "expense:text_after_label")

    for lab, v, pg in x.summary_values({"TOTAL", "AMOUNT_DUE", "AMOUNT_PAID"}):
        add("total", v["Text"], money(v["Text"]), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            f"expense:summary:TOTAL[{lab}]")
    for lab, v, pg in x.summary_values({"SUBTOTAL"}, r"SALE|SUB\s*TOTAL"):
        add("total", v["Text"], money(v["Text"]), v.get("Confidence"), _loc(v.get("Geometry"), pg),
            f"expense:summary:SUBTOTAL[{lab}]")

    taxes = [(lab, v, pg) for lab, v, pg in x.summary_values({"TAX", "OTHER"}, r"GST|HST|PST")]
    for b in x.lines:
        if re.search(r"(GST|HST|PST).*INCL.*\d\.\d{2}", b["Text"], re.I):
            taxes.append((b["Text"], {"Text": b["Text"], "Confidence": b["Confidence"],
                                      "Geometry": b.get("Geometry")}, 1))
    for lab, v, pg in taxes:
        amount = money(v["Text"])
        if amount is None or re.search(r"tax on \$0\.00", lab, re.I):
            continue
        key = ("hst_provincial" if re.search(r"P-?HST", lab + v["Text"], re.I) else
               "hst_federal" if re.search(r"F-?HST", lab + v["Text"], re.I) else
               "pst" if re.search(r"PST", lab, re.I) else "gst")
        add(key, v["Text"], amount, v.get("Confidence"), _loc(v.get("Geometry"), pg), f"expense:tax[{lab.strip()}]")

    upper = x.text.upper()
    for pattern, method in [(r"FLEET", "fleet card"), (r"INTERAC|DEBIT|CHEQUING", "debit"),
                            (r"CREDIT|VISA|UISA|MASTERCARD|AMEX", "credit")]:
        if re.search(pattern, upper):
            add("payment_method", pattern, method, None, "text", "expense:text_keyword")
            break

    m = re.search(r"\b([A-Z][0-9OIlSB][A-Z])\s?([0-9OIlSB][A-Z][0-9OIlSB])\b", x.text)
    if m:
        fixed = m.group(1)[0] + m.group(1)[1].translate(str.maketrans("OIlSB", "01158")) + m.group(1)[2] \
            + " " + "".join(c.translate(str.maketrans("OIlSB", "01158")) if i != 1 else c
                            for i, c in enumerate(m.group(2)))
        add("postal_code", m.group(0), fixed, None, "text", "expense:text_regex")
    return r


def valid_time(text: str) -> bool:
    m = re.match(r"(\d{1,2}):(\d{2})", text or "")
    return bool(m) and int(m[1]) < 24 and int(m[2]) < 60


def _pick(readings: list[Reading], valid=None) -> Reading | None:
    if valid:
        readings = [r for r in readings if valid(r)]
    if not readings:
        return None
    return max(readings, key=lambda r: r.confidence if r.confidence is not None else 0)


def _province(readings: dict[str, list[Reading]]) -> str | None:
    blob = " ".join(r.raw for k in ("vendor_address", "city") for r in readings.get(k, []))
    for name, code in PROVINCE_NAMES.items():
        if name in blob.lower():
            return code
    for tok in re.findall(r"\b([A-Z]{2})\b", blob):
        if tok in PROVINCES:
            return tok
    return None


def parse_receipt(payload: dict, doc_alt_text: str | None) -> tuple[list[dict], list[FieldValue], list[Flag]]:
    doc_id = payload["doc_id"]
    x = ExpenseDoc(payload["response"])

    if re.search(r"CCYYMMDD|TOTAL LOCAL PURCHASES", x.text):
        return parse_statement(payload, x)

    rid = f"{doc_id}:t1"
    readings = _readings_receipt(x)
    fields, flags = [], []
    chosen: dict[str, Reading | None] = {}

    rules = {
        "litres": lambda r: isinstance(r.value, float) and r.value >= MIN_LITRES,
        "price_per_litre": lambda r: isinstance(r.value, float) and 0.5 <= r.value <= 3.0,
        "phone": lambda r: r.value is not None,
        "txn_time": lambda r: valid_time(str(r.value)),
    }
    for field, rs in readings.items():
        chosen[field] = _pick(rs, rules.get(field))

    # several totals: prefer the one that agrees with litres x price, then the most confident
    province = _province(readings)
    totals = [r for r in readings.get("total", []) if r.value is not None]
    distinct_totals = sorted({r.value for r in totals})
    if len(distinct_totals) > 1:
        lit, ppl = chosen.get("litres"), chosen.get("price_per_litre")
        witnesses = {}
        if lit and ppl:
            witnesses["litres x price"] = lit.value * ppl.value
        if chosen.get("gst") and province in ("AB", "BC", "SK", "MB"):
            witnesses["GST x 21"] = chosen["gst"].value * 21
        if chosen.get("hst_federal") and chosen.get("hst_provincial"):
            witnesses["HST x 113/13"] = (chosen["hst_federal"].value + chosen["hst_provincial"].value) * 113 / 13
        if witnesses:
            chosen["total"] = min(totals, key=lambda r: (sum(abs(r.value - w) for w in witnesses.values()),
                                                         -(r.confidence or 0)))
            rule = "closest to " + ", ".join(f"{k} ({w:.2f})" for k, w in witnesses.items())
        else:
            chosen["total"] = max(totals, key=lambda r: r.confidence or 0)
            rule = "highest OCR confidence"
        flags.append(Flag(rid, "CONFLICTING_VALUES", "EXT", "medium",
                          f"The receipt shows different totals ({', '.join(f'${v:.2f}' for v in distinct_totals)}); "
                          f"using ${chosen['total'].value:.2f} ({rule}).", "total",
                          "; ".join(f"{r.raw.strip()} at {r.confidence:.0f}%" for r in totals), "FI-14"))

    distinct_litres = sorted({r.value for r in readings.get("litres", []) if rules["litres"](r)})
    if len(distinct_litres) > 1:
        flags.append(Flag(rid, "CONFLICTING_VALUES", "EXT", "medium",
                          f"Litres read differently in different places ({', '.join(map(str, distinct_litres))}); "
                          f"using {chosen['litres'].value}.", "litres", None, "FI-14"))

    for field, rs in readings.items():
        for rd in rs:
            fields.append(FieldValue(rid, field, rd.raw, None if rd.value is None else str(rd.value),
                                     rd.confidence, doc_id, rd.location, rd.method, selected=rd is chosen.get(field)))

    def val(field):
        rd = chosen.get(field)
        return rd.value if rd else None

    def conf(field):
        rd = chosen.get(field)
        return rd.confidence if rd and (field not in rules or rules[field](rd)) else None

    city_raw = val("city")
    place = match_place(city_raw) if city_raw else None
    txn = {
        "transaction_id": rid, "doc_id": doc_id, "source_type": "receipt_image", "line_no": 1,
        "vendor_name": val("vendor_name"), "vendor_address": val("vendor_address"),
        "city_raw": city_raw, "city": place.place if place else None,
        "province": province or (place.province if place else None),
        "postal_code": val("postal_code"), "phone": val("phone"),
        "txn_date_raw": val("txn_date"), "txn_date": None, "txn_time": val("txn_time"),
        "receipt_number": val("receipt_number"),
        "fuel_product": val("fuel_product"),
        "fuel_type": FUEL_WORDS.get(str(val("fuel_product")).lower()) if val("fuel_product") else None,
        "litres": val("litres") if chosen.get("litres") and rules["litres"](chosen["litres"]) else None,
        "price_per_litre": val("price_per_litre") if chosen.get("price_per_litre") and
        rules["price_per_litre"](chosen["price_per_litre"]) else None,
        "total": val("total"),
        "gst": val("gst"), "hst_federal": val("hst_federal"), "hst_provincial": val("hst_provincial"), "pst": val("pst"),
        "payment_method": val("payment_method"), "vehicle_id": val("vehicle_id"), "purchaser": val("purchaser"),
        "site": None, "alt_text": doc_alt_text,
        "conf_date": conf("txn_date"), "conf_litres": conf("litres"), "conf_total": conf("total"),
    }
    if txn["txn_date_raw"]:
        cands = date_candidates(str(txn["txn_date_raw"]))
        if len(cands) == 1:
            txn["txn_date"] = next(iter(cands.values())).isoformat()
        else:
            flags.append(Flag(rid, "DATE_UNPARSEABLE", "EXT", "high",
                              f"Transaction date can't be read (\"{txn['txn_date_raw']}\").", "txn_date",
                              f"OCR confidence {conf('txn_date'):.0f}%", "FI-07"))
    if place and not place.exact and place.place:
        flags.append(Flag(rid, "PLACE_SPELLING", "EXT", "low",
                          f"City printed or read as \"{city_raw}\", matched to {place.place}, {place.province}.",
                          "city", f"match score {place.score}", "FI-14"))
    # never change a value silently: a reshaped postal code is flagged and its raw text kept
    pc = chosen.get("postal_code")
    if pc and re.sub(r"\s", "", pc.raw).upper() != re.sub(r"\s", "", str(pc.value)):
        flags.append(Flag(rid, "POSTAL_CODE_RESHAPED", "EXT", "low",
                          f"Postal code read as \"{pc.raw.strip()}\" and reshaped to {pc.value}: letters in digit "
                          f"positions were read as digits. Check it against the image.",
                          "postal_code", f"raw \"{pc.raw.strip()}\"", "FI-14"))

    # IFTA receipts must show litres, which "Pre-Auth" and "Prepay" slips may not
    if re.search(r"PRE-?\s?AUTH", x.text, re.I):
        flags.append(Flag(rid, "PREAUTH_RECEIPT", "EXT", "medium",
                          "Pre-authorization slip, not the final sale record.", None, None, "FI-06"))
    if re.search(r"DUPLICATE", x.text, re.I):
        flags.append(Flag(rid, "DUPLICATE_COPY", "EXT", "medium",
                          "Receipt is stamped DUPLICATE; it is a reprint and could be claimed twice.", None, None, "FI-03"))
    non_fuel = [i["ITEM"]["Text"] for i in x.items
                if "ITEM" in i and not fuel_type(i["ITEM"].get("Text", "")) and money(i.get("PRICE", {}).get("Text", "") or "")]
    txn["non_fuel_amount"] = sum(money(i["PRICE"]["Text"]) for i in x.items
                                 if "ITEM" in i and i["ITEM"]["Text"] in non_fuel) if non_fuel else 0.0
    if non_fuel:
        flags.append(Flag(rid, "NON_FUEL_ITEMS", "EXT", "low",
                          f"Receipt includes items that aren't fuel ({'; '.join(t.replace(chr(10), ' ') for t in non_fuel)}).",
                          "total", None, "FI-05"))
    return [txn], fields, flags


STATEMENT_LINE = re.compile(r"^(\d{8})\s+(\d{3,4})\s+(.+)$")


def parse_statement(payload: dict, x: ExpenseDoc) -> tuple[list[dict], list[FieldValue], list[Flag]]:
    """A monthly co-op statement holds several purchases; each becomes its own transaction."""
    doc_id = payload["doc_id"]
    header = _readings_receipt(x)
    txns, fields, flags = [], [], []
    lines = x.lines
    site = None
    n = 0
    for i, b in enumerate(lines):
        if re.search(r",\s*[A-Z]{2},\s*SITE\s+\d+", b["Text"]):
            site = b["Text"]
            continue
        m = STATEMENT_LINE.match(b["Text"])
        if not m:
            continue
        n += 1
        rid = f"{doc_id}:l{n}"
        values, used = [], []
        for nxt in lines[i + 1:i + 8]:
            if STATEMENT_LINE.match(nxt["Text"]) or re.match(r"CARD|TOTAL", nxt["Text"]):
                break
            values += [float(v.replace(",", "")) for v in re.findall(r"\d{1,3}(?:,\d{3})*\.\d{2,4}", nxt["Text"])]
            used.append(nxt["Text"])
            if len(values) >= 6:
                break
        nums = " | ".join(used)
        # column order on this statement: litres, price, fuel charge, price per litre, GST, total
        litres, base, charge, ppl, gst, total = (values + [None] * 6)[:6]
        product = m.group(3).split()[0]
        site_place = match_place(site.split(",")[0]) if site else None
        d = date_candidates(f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}")
        txn = {
            "transaction_id": rid, "doc_id": doc_id, "source_type": "statement_line", "line_no": n,
            "vendor_name": header["vendor_name"][0].value if header.get("vendor_name") else None,
            "vendor_address": header["vendor_address"][0].value if header.get("vendor_address") else None,
            "city_raw": site.split(",")[0] if site else None,
            "city": site_place.place if site_place else None,
            "province": site_place.province if site_place else None,
            "postal_code": None, "phone": None,
            "txn_date_raw": m.group(1), "txn_date": next(iter(d.values())).isoformat() if d else None,
            "txn_time": f"{m.group(2)[:2]}:{m.group(2)[2:]}", "receipt_number": header["receipt_number"][0].value if header.get("receipt_number") else None,
            "fuel_product": product.upper(), "fuel_type": FUEL_WORDS.get(product.lower()),
            "litres": litres, "price_per_litre": ppl, "total": total,
            "gst": gst, "hst_federal": None, "hst_provincial": None, "pst": None,
            "payment_method": "fleet card", "vehicle_id": None,
            "purchaser": header["purchaser"][0].value if header.get("purchaser") else None,
            "site": site, "alt_text": None,
            "conf_date": b["Confidence"], "conf_litres": lines[i + 1]["Confidence"], "conf_total": None,
            "fuel_charge_per_litre": charge, "price_before_charge": base,
        }
        txns.append(txn)
        loc = _loc(b.get("Geometry"))
        for field in ("txn_date", "fuel_product", "litres", "price_per_litre", "gst", "total"):
            raw = m.group(1) if field == "txn_date" else m.group(3) if field == "fuel_product" else nums
            fields.append(FieldValue(rid, field, raw, None if txn[field] is None else str(txn[field]),
                                     b["Confidence"], doc_id, loc, "expense:statement_row"))
    flags.append(Flag(doc_id, "MULTI_TRANSACTION_DOCUMENT", "CTX", "info",
                      f"Monthly statement split into {n} purchases, one row each.", None, None, "FI-09"))
    return txns, fields, flags
