# Data quality assessment

## Summary

- **Three documents, 172 records:** 17 fuel transactions, 21 typed trips (Log 1) and 134 scanned trip rows (Log 2). 17 of the Log 2 rows sit on a page that was scanned twice. That leaves **155 unique records: 138 trips and 17 transactions.**
- **Every problem becomes a flag with a reason.** The raw text is always kept beside the value used, and where a value had to be chosen, so is the rule that chose it. Values that can't be read stay empty and are left out of totals ([what went in and what was left out](#what-went-into-the-totals-and-what-was-left-out)).
- **No value is changed silently.** Review found that postal codes were being reshaped into the Canadian letter-digit pattern with no flag: receipt 1's "TBJ 1PB" became T8J 1P8, and the real code is T0J 1P0. Every reshaped postal code is now flagged (`POSTAL_CODE_RESHAPED`, 3 receipts), and the raw text is kept beside the value.
- **223 flags fall into three categories:** reading (extraction) or record-keeping issues (EXT, 88), possible business problems (BUS, 68) and context (CTX, 67). Counts are flags, not records: one record can carry several, and 47 records carry a business flag. They exclude the duplicate page; with it, the tables hold 96, 68 and 72.
- **Confidence and risk are scored apart.** EXT flags lower the confidence score; BUS flags feed the risk score. A record with both shows both. Low confidence means check the reading; a business flag means ask the carrier.
- **The biggest gaps are in what IFTA requires.** There is no usable vehicle ID on any log or receipt, and no province split in Log 1. No receipt with a readable date falls in Log 2's six months; receipt 13 (2022, month unreadable) might.
- **Severity:** 13 extraction and 14 business flags are high. Confidence across the 155 records: 133 High, 18 Medium, 4 Low.
- **OCR confidence is not accuracy.** Textract misread three digits on receipt 1 at over 99% confidence, and it labelled handwriting as printed. Only the date was caught, because only the date has a second source to check against. A visual review covered the handwriting on the scanned log; the receipts had none.
- **The receipt photos came from public web pages** (Yelp, MapQuest, Reddit, a receipt-generator site), according to their descriptions in the Word file. That explains the mix of years and provinces. The checks treat them as the carrier's evidence.

## Evidence received

| File | Contents | Records | Main problems |
|---|---|---|---|
| `Fuel_Invoices.docx` | 14 photos: 13 receipts and one monthly Co-op statement with 4 purchases | 17 transactions | Mostly small gasoline fills; no vehicle ID; one receipt with the same litres, price and total as another; one stamped DUPLICATE; one pre-authorization slip; two with unreadable dates |
| `Distance_log_1.xlsx` | Typed trip log, 2016 to 2025 | 21 trips | No vehicle ID and no province split; several vehicles in one log; 9 rows without a date; 5 end odometers calculated by formula; misspelled places |
| `Distance_log_2.pdf` | 7 scanned monthly trip sheets for one truck, Jan to Jun 2022 | 134 rows (117 unique) | One sheet scanned twice; pages out of order; handwritten and overwritten entries; earlier reviewer highlights; multi-stop trips written in one cell |

## What was found

### Reading and record-keeping issues (EXT, 88 flags)

| Issue | Flags | Example | How it's handled |
|---|---|---|---|
| Missing fields IFTA requires (P550.300, P540.100) | 23 | Receipts without vehicle ID, litres or total; logs without a vehicle ID or province split | Flagged; lowers completeness. Only presence is checked, not validity: receipt 13's vehicle ID reads "as" and passes. |
| Place spelling | 27 | "Lankey" read as Langley, BC | Matched to a reference place list; raw text kept |
| Postal code reshaped | 3 | Receipt 1's "TBJ 1PB" reshaped to T8J 1P8; the real code is T0J 1P0 | Flagged low; raw text kept; check against the image. A code that only lacked its space is not flagged. |
| Missing trip date | 9 | Log 1 rows with an empty date cell | Flagged; confidence capped at 79; left out of dated totals |
| End odometer calculated by formula | 5 | `=106212+625` | Cached value used; flagged as not observed |
| Province split doesn't add up | 3 | AB + BC = 800 km, total 850 km | Flagged high; confidence capped at 79 |
| Odometer and distance column disagree | 2 | Odometer moved 625 km, column says 1,625 | Both kept and flagged high; confidence capped at 79. The distance column is used because it is what the carrier reported; the odometer value is kept as the alternative for the audit. |
| Unreadable or overwritten value | 4 | AB fuel overwritten as 463 or 963 L; dates read as "2016- 33 16" and "20220.04"; fuel read as "q63" | Flagged high; the value stays empty; an unreadable key value caps confidence at 50 (always Low) |
| Handwritten entry | 2 | BC fuel 345 L written by hand on a typed row | Flagged; the field's extraction score is capped at 0.6 |
| Two totals on one receipt, or arithmetic off | 2 | $41.03 and $41.63 on the same receipt | Both readings kept and flagged. $41.63 is used: its combined distance from litres × price ($41.32) and from GST × 21 ($41.58) is the smallest. Neither total matches exactly. |
| Receipt type | 2 | DUPLICATE reprint; pre-authorization slip | Flagged; lowers reliability |
| Duplicate page | 1 (17 rows) | Page 6 repeats all 17 trips of page 5 | Rows kept in silver, left out of gold |
| OCR misread | 1 caught (3 on receipt 1) | Date read as 2022-08-18 at 99.98%; the receipt and its trip say 08-10. The same 0-to-8 misread hit the postal code (now flagged as reshaped) and the phone number (not caught). | Date kept as read; receipt matched to the trip by a stated rule ("one misread digit") and flagged |
| Other | 4 | Low OCR confidence (below 80% on the date, litres or total), a date typed as text, a non-fuel item, pages out of date order | Flagged low or medium |

### Possible business problems (BUS, 68 flags)

These feed the risk score. [findings.md](findings.md) shows how they become audit cases.

| Issue | Flags | Example |
|---|---|---|
| Distance or province split implausible against realistic routes | 16 | Agassiz to Hinton with 200 of 1,000 km in BC |
| Gasoline fills sized for a car or pickup, not an IFTA-qualified truck | 11 | 29.23 L of gasoline in Langley |
| Fuel that doesn't fit the distance | 8 | 680 L bought where about 227 L could have been burned; 3,250 km on 46 L |
| Location jumps with a continuous odometer | 7 | Ends in Valleyview; the next trip starts in Chetwynd |
| Fuel with no matching travel | 5 | 1,257 L on the Co-op statement in September 2022, plus receipt 13 (600 L), whose station and date can't be read |
| Copied or fabricated receipts | 4 (on 2 receipts) | Identical litres, price and total; a US phone area code on a BC receipt; an image described as from a receipt generator |
| Driving hours | 4 | 3,250 km in one day |
| Same odometer range twice | 2 | 41,908 to 41,938 in 2016 and in 2020 |
| No receipts for a whole log | 1 | 52,871 L recorded on Log 2, no receipt in the package |
| Other | 10 | Unusual by the anomaly models (4), unlogged distance (2), round odometer readings (2), route outlier (1), several vehicles in one log (1) |

### Context (CTX, 67 flags)

Multi-stop trips (44), earlier reviewer highlights (17), handwritten notes on the sheets (3), ambiguous dates resolved (2), and one statement split into 4 purchases (1). These don't change any score. They tell an auditor what else is on the page.

### Severity

| Severity | EXT | BUS |
|---|---|---|
| High | A key value is wrong, missing or unreadable; the record can't be used as it is | Hard to explain by normal operation: copied receipt, fuel with no trip, over the driving limit, km moved to a lower-tax province |
| Medium | A value is derived, hand-edited or a required field is missing | Implausible, but could have an innocent cause |
| Low | Cosmetic: spelling, text dates | A pointer only: model votes, short multi-stop trips |

## What went into the totals, and what was left out

| Item | Effect | Why |
|---|---|---|
| Handwritten fuel: BC 345 L on 21 Jan, AB 550 L on 7 Feb 2022 | **Included** in the 52,871 L and flagged; about $164 of credit at Q1 rates | Readable and plausible, but added by hand to typed rows; an auditor should confirm them before credit is allowed |
| 550 km on 3 trips whose province split doesn't add up | **Included** in total km, assigned to no province | The total is recorded; the split isn't |
| Overwritten AB fuel on 4 Apr 2022 (463 or 963 L) | Left out of the 52,871 L and Q2 AB fuel; including it would raise Q2 BC tax by $43 or $89 | Can't be read; guessing either value would be a silent correction |
| The duplicate page (17 rows) | Not in any gold table | Would double-count 13,210 km |
| Log 1 | Not in the quarterly return or the trends | No province split, several vehicles |
| Undated trips (9 in Log 1) | Not in dated totals | Can't be placed in a quarter |

## Conflicting values: which source wins

| Conflict | Rule | Recorded as |
|---|---|---|
| Two readings of one value on the same document | The reading that agrees with the document's own arithmetic; otherwise the highest OCR confidence | `CONFLICTING_VALUES` with every reading and the rule |
| Receipt and trip log disagree | Neither is overwritten. The receipt is the evidence for fuel bought and the log for distance driven. The auditor resolves the gap, and fuel without support is not credited. Source reliability (statement 0.95, receipt 0.9, log 0.8) only affects confidence. | `match_rule` on the transaction, plus a flag |
| Ambiguous date format in Log 1 | Read day-first, because the matching receipts confirm it, although the cells are formatted month-first (mm-dd-yy). Those receipts are then matched to the trips by date, so for the 2 rows involved, the match is not independent evidence. | `DATE_AMBIGUOUS_RESOLVED` with `resolution_rule` |
| Odometer and distance column | Both kept and flagged; the distance column is used | `ODOMETER_DISTANCE_MISMATCH`, confidence capped |
| Textract and visual review (handwriting) | The visual review in `reference/manual_review.csv` adds what Textract can't see; it never replaces a Textract value | `HANDWRITTEN_ENTRY` or `OVERWRITTEN_VALUE`, with the field capped |

## Extraction error or business anomaly?

| | Extraction error (EXT) | Business anomaly (BUS) |
|---|---|---|
| Question | Was the document read correctly? | Does the document suggest underpayment? |
| Typical cause | Poor scan, handwriting, formula, missing field | Distance moved between provinces, fuel with no travel, a copied receipt |
| Effect | Lowers the confidence score | Adds risk points and builds audit cases |
| Auditor action | Check the value against the image | Ask the carrier for supporting records |

**How the two combine:**

| | No business flag | Business flag |
|---|---|---|
| **High confidence** | Use as recorded (a clean Log 2 row) | Ask the carrier (case 2: read cleanly, odometer copied) |
| **Medium or Low confidence** | Check the image (fuel read as "q63") | Check the reading, then judge (receipt 13: date unreadable, no trip) |

**Borderline cases:**
- **Receipt 13** shows how the two kinds can be linked: its unreadable station and date (EXT) are why it can't be tied to a trip (BUS). Check the image before treating it as a business problem.
- **The overwritten fuel entry** is EXT because the value is uncertain. It would become BUS if the higher reading proved real.
- **Receipt arithmetic that doesn't add up** is scored as EXT only, but it could also mean an altered receipt.

## Thresholds and assumptions

| Check | Threshold | Basis |
|---|---|---|
| Record arithmetic | 1 km for distances; $0.05 plus 0.2% of the total for money | Rounding on the documents |
| Road distance estimate | Straight-line legs × 1.3 (1.4 in BC); any route within 25% of the shortest counts as realistic | Assumption |
| Route distance | Off by more than 25% *and* more than 40 km from a realistic route | Assumption; short multi-stop trips are low severity |
| Province split | Off by more than 100 km *and* more than 10% of the trip, on every realistic route | Assumption |
| Receipt to trip | Station within 60 km of the route, within 1 day | Assumption |
| Same-route outlier | Robust z above 3.5 and 15% from the route's median, at least 4 trips on the route | Common outlier cut-off |
| Driving hours | Over 1,300 km on one date exceeds the limit; over 1,150 km is close | 13-hour limit (SOR/2005-313) at about 90 to 100 km/h, for one driver. A team of two, or a trip logged on one line over several days, would explain it. |
| Fuel economy | 39.5 L/100 km for a heavy truck; 57.6 ± 5 for a B-train | NRCan |
| Tank size | 1,200 L | Assumption; no official source |
| Fill larger than use | More than 400 L above what could have been burned since the last fill | Assumption |
| Confidence caps | 79 if a check fails or a key value is missing; 50 if a key value can't be read | [confidence_scoring.md](confidence_scoring.md) |

Road factors, route and split tolerances, driving limits, fuel economy, tank size and the receipt match window are in `reference/benchmarks.yaml`. The others are constants at the top of the check code.

## Where it runs

The checks run in the silver and gold Glue jobs. Every flag lands in `silver_dq_flags` or `gold_risk_flags` and can be queried in Athena (saved query *2 findings by type*). Every value is traceable through `silver_field_values` ([dataset.md](dataset.md)).

## Limits

- **Handwriting comes from a visual review of 7 pages**, because Textract marked every word as printed. In production, this would be an Amazon A2I review queue.
- **The "receipt generator" finding exists only because of how this test file was made.** Real carrier receipts would not carry such descriptions.
- **The confidence weights were checked against an expected band for each of the 155 records,** set by an LLM (large language model) that read each source document, with 96.8% agreement. The missing-key cap was added after the first comparison, so this is a sanity check, not an independent validation. See [confidence_scoring.md](confidence_scoring.md).
- **Misreads are caught only where a second source exists.** A value with nothing to compare against, such as a phone number, is trusted as read. A postal code that had to be reshaped is flagged.
