# Findings and audit priorities

The evidence: 14 fuel receipt photos (`Fuel_Invoices.docx`); **Log 1**, a typed trip log covering 2016 to 2025 (`Distance_log_1.xlsx`); and **Log 2**, 7 scanned monthly trip sheets for one truck, January to June 2022 (`Distance_log_2.pdf`).

## Summary

- **Audit first: the Log 2 truck.** Its sheets record 52,871 L of fuel and the package has no receipt for any of it. That is $5,722 of tax-paid fuel credit with no support: $3,188 owed to Alberta and $2,534 to BC. One trip also moves 480 km out of BC.
- **Second: two Log 1 trips with identical odometer readings four years apart.** Each is backed by a receipt with the same litres, price and total. The amounts are small, but this tests whether any of the carrier's receipts can be trusted.
- **Third: fuel bought with no travel.** 1,257 L were bought at Wainwright and Vermilion on 9 to 23 September 2022, with no trip recorded near either town. Alberta's fuel tax was $0 then, but fuel with no trips points to kilometres that weren't reported, possibly in a province that does tax fuel.
- **The ranking holds up.** The top 3 stays the same in 14 of 16 weight changes tested. It changes only when high or medium findings are given no weight at all.
- **The package can't be read as one vehicle's return.** Log 1 mixes several vehicles. 11 of the 17 fuel purchases are gasoline, and the 10 with a readable quantity are 18 to 94 L: car or pickup fills, not an IFTA-qualified truck.

## Top 3 to audit first

| # | Case | What it points to | Main evidence | Ask the carrier for |
|---|---|---|---|---|
| 1 | Log 2, one truck, 117 trips | Fuel claimed without support; distance moved between provinces | No receipts for 52,871 L. Agassiz to Hinton logged with 200 of 1,000 km in BC, where the realistic route with the least BC driving still has about 680. 7 location jumps; 3 fills larger than the truck could have burned. | Fuel receipts or fleet-card statements for Q1 and Q2 2022; GPS or ELD records for the flagged trips |
| 2 | Log 1 rows 5 and 19, with fuel receipts 5 and 7 | Copied or invented evidence | Same odometer readings (41,908 to 41,938) on trips in 2016 and 2020. Both receipts show 29.23 L at $1.129/L, $33.00. Receipt 5 misspells its own station ("SShell", "Steet", "Lankey") and has a US area code (678). | Original receipts; the vehicle's odometer and service history |
| 3 | Fuel with no travel (Co-op statement, September 2022) | Fuel bought for travel that isn't in the package | 4 purchases (1,189 L diesel, 68 L gasoline) with no trip within a day of either town | Trip records for September 2022 for every vehicle, and which vehicle each purchase was for |

**Also worth opening:**
- **Receipt 13 (600 L diesel)** has no readable station or month (2022). It is part of case 3 in the pipeline, but it is a reading gap first: check the image before treating it as a business problem. If it falls in January to March 2022, it is worth about $78 at Alberta's rate of $0.13/L, and it may cover part of Log 2's period.
- **Log 1 row 18** logs 3,250 km from Caledon, ON to Red Deer, AB on one date, against a 13-hour daily driving limit. The only fuel linked to it is a 46 L gasoline receipt, about 4% of what a heavy truck needs. That link is weak: the receipt's date can't be read, so it was matched by place and year only.

### The money in case 1

| | Alberta | BC | Total |
|---|---|---|---|
| Tax-paid credit with no receipts | $3,188 (Q1) | $2,534 (Q1 $950, Q2 $1,584) | $5,722 |
| Kilometres moved between provinces | +$21 (Q1) | +$26 (Q2 +$68, Q1 −$42) | +$47 |
| **Net exposure** | **$3,208** | **$2,560** | **$5,768** |

This assumes the carrier's return claimed credit for the fuel on its sheets; the return itself is not in the package. Amounts are rounded to the dollar, so some totals differ from the sum of their parts by $1. The case score uses $5,790: the credit plus the one trip that moved kilometres out of BC. The two trips that moved kilometres *into* BC raise the carrier's own tax, which points to clerical slips rather than intent.

| Scenario for the Log 2 truck (Q1 and Q2 2022) | Tax owed | Change |
|---|---|---|
| As logged, with credit for the fuel on the sheets | $1,097 | — |
| Credit disallowed: no receipts | $6,819 | +$5,722 |
| IFTA default of 4.0 mpg with no credit, as for inadequate records | $7,510 | +$6,413 |

Source: `analysis/ifta_scenarios.py`.

### Why these three, and in this order

| Case | Score | Why it ranks here |
|---|---|---|
| 1. Log 2 | 281.5 | Ten different kinds of business finding across 117 trips, and the only material dollar amount. It still leads without the unsupported-fuel finding (202 against 190), so the fuel decides its dollars, not its rank. |
| 2. Log 1 rows 5 and 19 | 190 | The strongest case of copied evidence. It is ranked for credibility, not dollars: if these receipts are invented, none of the carrier's receipts can be relied on for case 1. In a real file, trips from 2016 and 2020 would be past IFTA's four-year record period, so it would serve as a credibility test rather than a tax finding. Without the receipt-generator finding (see below), it still scores 150. |
| 3. Fuel with no travel | 76 | The only case of its kind. The list takes the strongest case of each kind of problem, so a third kind appears even though Log 1 row 18 (100) scores higher. Without receipt 13, it scores 72. |

### What could explain them innocently

| Case | Possible innocent explanation | How to rule it out |
|---|---|---|
| 1 | Receipts kept elsewhere, or fuel bought on a fleet card | Fleet-card statements for January to June 2022 |
| 2 | Odometer replaced or reset; a template row copied by mistake | Service records; the carrier's original log |
| 3 | Fuel for a vehicle whose trips are not in this package | Trip records for every vehicle in September 2022 |

The receipt-generator evidence on receipt 5 comes from the image's description in the Word file. All the receipt images carry web-page titles (Yelp, MapQuest, Reddit), so this points to where the test images came from, not to the carrier. It is supporting evidence only.

## Recommendations

1. **Open case 1 now.** Ask for fuel receipts or fleet-card statements for Q1 and Q2 2022, and ELD or GPS data for the 3 trips with implausible province splits. Without receipts, the $5,722 credit is not supported under IFTA's fuel-record rules (P550).
2. **Ask about cases 2 and 3 in the same request.** Neither carries material tax at stake, but both test whether the carrier's evidence can be relied on.
3. **Treat Log 1 as outside IFTA until shown otherwise.** It mixes several vehicles and car-sized gasoline fills. Ask which vehicles are IFTA-qualified.
4. **Require a vehicle ID on every receipt and log.** Without it, fuel can only be linked to trips by place and date, and every finding here is weaker for it.
5. **Record the outcome of each case,** so the confidence and risk weights can be calibrated instead of set by judgement.

**Next step:** a three-month pilot that measures review time and hit rate (the share of opened cases that lead to an assessment). Plan and team: [aws_design.md](aws_design.md#future-state-6-months-and-a-team).

## Two records explained for an auditor

### Copied evidence: Log 1, row 19, and fuel receipt 7

**Sources:** `Distance_log_1.xlsx`, sheet row 19; image 7 in `Fuel_Invoices.docx`.

The log says the truck drove from Langley to Burnaby on 4 May 2016, with the odometer going from 41,908 to 41,938 km. Receipt 7 matches it: Shell, Langley, the same day, 29.23 L of gasoline for $33.00.

Three things don't add up:

1. **The same odometer readings appear on another trip.** Row 5 shows the same route on 23 August 2020, from 41,908 to 41,938 km. A vehicle can't cover the same 30 km of odometer twice, four years apart, unless the odometer was replaced.
2. **The receipt for the 2020 trip copies this one.** Receipt 5 shows the same litres, price per litre and total as receipt 7. Two genuine purchases matching to a tenth of a litre is very unlikely.
3. **Receipt 5 is badly made.** It reads "SShell Canada, 8787 898 Steet, Lankey BC", with a US phone area code. Log row 5 spells the town "Lankey" too, which suggests the receipt and the log entry were made together.

**What it means:** at least one of the two trips and its receipt is probably not genuine. Both fills are also car-sized gasoline, so the vehicle is unlikely to be an IFTA-qualified truck.

**How reliable the reading is:** all of these values were read cleanly. The trip scores 90.8 out of 100 and each receipt 90.5, all in the High confidence band. This is a business problem, not a scanning error.

### Kilometres moved out of BC: Log 2, Agassiz to Hinton, 25 April 2022

The sheet logs 1,000 km: 800 in Alberta and 200 in BC. Agassiz is in the Fraser Valley, so most of any realistic route to Hinton runs through BC. Even the route with the least BC driving has about 68% in BC, about 680 km. Moving 480 km to Alberta, where diesel was untaxed that quarter, lowers BC tax by $68. The estimate uses straight-line legs and a road factor; a routing check would confirm it.

To see every value of a record next to the text and cell it came from, run Athena saved query *5 trace a record to the source*. It ships set to this trip.

## How cases are ranked

- **Only business findings count toward risk.** Extraction issues lower the confidence score instead, so a poorly scanned page doesn't look suspicious.
- **Points:** high 40, medium 20, low 5 per kind of finding. Each repeat of the same finding adds 10%, and every $100 at stake adds 1 point, up to 40.
- **Records that point at each other form one case:** a receipt and its trip, two trips with the same odometer readings, a receipt and its copy. All fuel with no travel is one case, and the Log 2 truck is one case. That gives 15 cases, covering the 47 records with business findings (of 155) plus 3 findings about a whole log or month.
- **The top 3 covers three different problems:** the strongest case of each kind. A second case of the same kind is shown only if it scores at least half as much: here, Log 1 row 18 next to case 2.
- **Sensitivity:** each severity's points were halved, doubled or switched off, along with equal points, the repeat bonus and the dollar settings. The top 3 was unchanged in 14 of 16 changes. With high findings switched off, case 2 drops out (its main findings are all high), case 3 moves to second and Log 1 row 8 comes in third. With medium findings off, case 2 moves to first. Script: `analysis/ranking_sensitivity.py`.

Code: `src/ifta_audit/gold/risk.py`. Athena saved query: *1 audit priorities*.

## What the analytics found

| Method | What it looks for | Result |
|---|---|---|
| Rules | Anything that can be stated precisely: copied receipts, fuel with no trip, driving-hours limits, odometer gaps, required IFTA fields | 2 copied receipts, 5 purchases with no trip, 1 day over the driving limit, among others |
| Route comparison | Logged distance and BC/AB split against realistic road routes | 13 of 138 trips with an implausible distance; 3 with an implausible province split |
| Robust z-score | A trip against the same route on other days | Chetwynd to Nisku logged 1,150 km against a median of 875 km over 4 trips (z = 7.4) |
| Fuel economy | Log 2's monthly L/100 km against the NRCan B-train figure (57.6 ± 5) | April 2022 at 46.3: too little fuel for the distance. With the unreadable April entry it would be 48.9 or 51.8, still below the range. |
| Isolation Forest, Local Outlier Factor (LOF), k-means | Log 2 trips unusual across several features at once | 4 of 117 trips flagged by at least 2 of the 3 models |

Together: 68 business findings, 35 of them in Log 2.

### Machine learning

- **Why these methods:** there are no labelled audit outcomes, so the models have to be unsupervised. Each one looks for a different kind of "unusual". Isolation Forest asks how easily a trip is isolated. Local Outlier Factor asks how sparse its neighbourhood is. k-means groups trips by distance and BC share, then measures how far each trip sits from its group's centre.
- **Data:** the 117 Log 2 trips only. Log 1 is too small and mixes vehicles. Isolation Forest and LOF use nine features ([features.md](features.md)); k-means uses two. Scores are scaled within each run.
- **Vote:** a trip is reported only when at least 2 of the 3 models mark it among their top 5%. Each model marked 6 trips, and 4 reached agreement.
- **What it adds:** all 4 were already flagged by rules. The models use many of the same features as the rules, so agreement is expected and adds little new evidence. Two of the 4 are short loop trips around Nisku that may well be legitimate. The models are kept as a second check, and for patterns no rule describes once there is more data. Their flags are low severity.
- **Behaviour groups:** 4 groups, the largest "AB-BC cross-border, long haul" (52 trips). See `docs/figures/behaviour_groups.png`.
- **Where it runs:** inside the Glue gold job on AWS, and locally. Local runs are logged to MLflow; it isn't installed on Glue, so AWS runs aren't tracked yet. Walkthrough: `notebooks/anomaly_detection.ipynb`.

## IFTA return rebuilt for the Log 2 truck

| Quarter | Trips | km | Fuel (L) | L/100 km | BC km logged | BC km on realistic routes | Tax effect of the BC km | Credit with no receipts |
|---|---|---|---|---|---|---|---|---|
| 2022Q1 | 57 | 51,130 | 28,080 | 54.9 | 11,730 | 11,442 | −$21.69 | $4,138 |
| 2022Q2 | 60 | 48,980 | 24,791 | 50.6 | 16,170 | 16,650 | +$68.05 | $1,584 |

- The province split moves little tax. In Q1 two trips logged more BC kilometres than their routes allow, which raised the carrier's own tax, so correcting Q1 lowers the tax owed by $21.69. In Q2 the Agassiz to Hinton trip moved 480 km out of BC (+$68.05).
- **The exposure is the unsupported credit.**
- The totals leave out one Q2 fuel entry that was overwritten by hand (463 or 963 L). Including it would raise Q2 BC tax by $43 or $89.

Athena saved query: *3 quarterly IFTA return rebuilt*.

## Limitations

| Limit | Rating | Effect | How to close it |
|---|---|---|---|
| The carrier's own IFTA return is not in the package | Medium | The return is rebuilt from the logs, so case 1 assumes the carrier claimed credit for the fuel on its sheets | Compare with the filed return before contacting the carrier |
| No vehicle IDs | High | Receipts are linked to trips by place and date only, and a different link would change some findings | Ask for a vehicle ID on every receipt and every log |
| Route distances are estimates | Medium | From a place list and road factors, not a routing engine. Short multi-stop trips can legitimately run longer, so those flags are low severity. The route z-score compares a trip with as few as 4 trips on the same route. | Ask for GPS or logbook (ELD) records for the flagged trips |
| No past audit outcomes | Medium | One carrier, three documents, 155 records. The scores rank this package; they are not calibrated. The models have no labels, so they serve as a second check on the rules. | Record each audit outcome and recalibrate |
| Handwriting on the scanned log came from a visual review | Low | Textract marked every word as printed, so `reference/manual_review.csv` adds the handwritten entries. The receipts had no such review, so a misread there can go unnoticed: Textract misread three digits on receipt 1 at over 99% confidence, and only the date was caught. | An Amazon A2I review queue in production |
| The prototype ran in `us-east-2` | Low today | My individual AWS account is fixed to that region. The data is fictitious. | Production: an organization account in `ca-central-1`, data handled as Protected B, a privacy impact assessment |
