# Confidence scoring

Every trip and fuel transaction in the silver layer carries a confidence score from 0 to 100, a band (High, Medium, Low) and a short list of the reasons it lost points.

## What the score means

The score answers one question: **can the values in this record be trusted to match the source document?** It is deliberately not a measure of suspicion. A receipt that was forged but printed cleanly can score High, because the numbers were captured correctly; whether the receipt itself is genuine is a separate question handled by the risk scoring. Keeping the two apart is what lets an auditor tell an extraction problem from a business problem.

## Factors

| Factor | Weight | How it is measured |
|---|---|---|
| Extraction | 35% | Lowest OCR confidence among the key fields (trips: date, odometers, distance, origin, destination, and km and litres by province; fuel purchases: date, litres, total, fuel product and vendor). Typed spreadsheet values count as 1.0; values calculated by a formula, handwritten or overwritten are capped at 0.6, 0.6 and 0.3. |
| Consistency | 25% | Share of the record's own arithmetic it passes: end − start odometer = distance, km by province add up to the total, litres × price = total, tax lines match the total, only one total printed. If none of these can be checked, the factor is 0.5: nothing contradicts the record, but nothing confirms it either. |
| Completeness | 25% | Share of the fields IFTA requires: P550.300 for fuel receipts (date, seller name and address, litres, fuel type, price, vehicle ID, purchaser), P540.100 for trip records (date, origin, destination, odometers, total distance, distance by jurisdiction, vehicle ID). |
| Reliability | 15% | Who produced the record. A vendor's monthly statement (0.95) ranks above a single receipt (0.9), which ranks above the carrier's own log (0.8). Reduced for a duplicate copy or pre-authorization slip (−0.2), a hand-added entry (−0.2), a formula-derived value (−0.2) and an overwritten value (−0.3). |

Image quality is already reflected in the extraction factor, so reliability is about the origin of the record, not how sharp the photo is.

## Caps

- A record that fails one of its own arithmetic checks is capped at **79**, so it can never be High.
- A record missing a value the audit depends on (a trip's date, odometers or distance; a fuel purchase's date or litres) is also capped at **79**. Without a date a trip can't be placed in a quarter; without litres a receipt can't support a fuel credit.
- A record with a key value that can't be read at all (an unparseable date, a figure Textract returned as "q63") is capped at **50**, so it is always Low.

## Choosing the weights

The weights started as a judgement, so they were tested. Each of the 155 records (duplicate page excluded) has an expected band, set by an LLM (large language model) that read its source document and wrote a reason for every record that isn't a clean trip-sheet row (`reference/confidence_review_labels.csv`). Ten schemes were then scored against those expected bands (`analysis/compare_confidence_schemes.py`).

| Scheme | Agreement, all | Agreement, 44 difficult records | Medium found | Low found | Low scored High |
|---|---|---|---|---|---|
| **J. 35/25/25/15 + caps + missing-key cap (chosen)** | **96.8%** | **88.6%** | **93%** | 50% | 0 |
| A. 35/25/25/15 + caps (first version) | 93.5% | 77.3% | 60% | 50% | 0 |
| B. Equal weights + caps | 93.5% | 77.3% | 60% | 50% | 0 |
| E. Completeness-heavy (25/20/40/15) + caps | 92.9% | 75.0% | 60% | 50% | 0 |
| G. Geometric mean, current weights + caps | 92.3% | 72.7% | 53% | 50% | 0 |
| C. Extraction-heavy (50/20/20/10) + caps | 91.6% | 70.5% | 47% | 50% | 0 |
| D. Consistency-heavy (25/45/20/10) + caps | 91.6% | 70.5% | 40% | 50% | 0 |
| H. 35/25/25/15, no caps | 89.7% | 63.6% | 40% | 12.5% | 1 |
| I. Rules only (worst flag severity, no score) | 87.1% | 54.5% | 60% | 50% | 0 |
| F. Weakest link (lowest factor) | 81.9% | 36.4% | 53% | 50% | 0 |

What the comparison shows:

- **The exact weights matter little.** A, B and E agree with the expected bands within a point of each other, so the score is not fragile. The 35/25/25/15 split was kept because it puts most of the weight on whether the numbers are right.
- **The caps matter a lot.** Without them (H), only one of the eight Low records is found and an unreadable record comes out High.
- **The missing-key cap is the single biggest improvement**, lifting agreement on the difficult records from 77% to 89%. It follows the same logic as the unreadable cap: a record that lacks a value the audit depends on can't be trusted at face value.
- **Rules alone (I) are not enough.** They can't rank records, and because no receipt has a usable vehicle ID, no receipt can be High.
- **The weakest-link rule (F) is too harsh.** One poor factor, usually completeness, drags clean records down.

Remaining disagreements (5 of 155): four Log 1 rows with no date and a formula-derived end odometer score Medium where the expected band is Low, and one pre-authorization slip scores High where it is Medium. Both are borderline; Medium already tells the auditor to verify.

Caveats: the bands come from one LLM's reading, not from audit outcomes; only 23 of the 155 records have an expected band below High (the score itself puts 22 below High); and the missing-key cap was added after reviewing the first version's misses, so the test is not independent of the design. It is a sanity check, not a calibration. With real audit outcomes the weights could be fitted properly.

## How an auditor should read it

| Band | Score | Meaning | Suggested handling |
|---|---|---|---|
| High | 80–100 | Captured cleanly and internally consistent | Use the values as recorded. Still subject to the risk review. |
| Medium | 60–79 | Usable, but something in the record is derived, hand-edited, unverifiable or contradictory | Check the fields named in the reasons against the source image before relying on them. |
| Low | below 60 | A key value is unreadable or the record contradicts itself badly | Don't rely on the record until it has been checked against the original or confirmed with the carrier. |

## Who reviews what

The system ranks and explains; people make every decision.

| Band | Records today | Who checks it now | At 100 million files |
|---|---|---|---|
| High (80–100) | 133 | Used as recorded | A random sample goes to a person, to measure the error rate |
| Medium (60–79) | 18 | A person checks the fields named in the reasons | An LLM (large language model) checks first, then a person |
| Low (below 60) | 4 | A person verifies the record first | Always a person (Amazon A2I review queue) |
| Any business flag | 47 | The auditor, at any score | The auditor, at any score |

- **LLM guardrails:** it never edits a value, it saves a verdict with a reason, and it is tested on reviewer labels before it clears anything ([aws_design.md](aws_design.md#tier-2-100k-to-1m-files)).
- **Not built yet:** 22 records need their reading checked today, so a person is faster than setting up an LLM or A2I. Each decision is saved, so the scores can be recalibrated.

## Limits

- OCR confidence is not accuracy. Textract read receipt #1's date as 2022/08/18 at 99.98% confidence; the receipt says 08/10. Single-record checks can't catch this. Comparing the receipt with the trip it belongs to can, and that cross-source agreement is applied in the gold layer.
- Textract labelled every word on the scanned trip sheets as printed, including handwritten entries. Handwriting therefore comes from a visual review (`reference/manual_review.csv`), which in production would be a human review queue.
- The weights are a judgement, not a fitted model. They put most of the weight on whether the numbers are right (extraction and consistency, 60%) and less on admissibility and provenance. With labelled audit outcomes they could be calibrated.
