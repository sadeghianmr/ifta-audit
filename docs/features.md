# Feature engineering

**Log 1** is the typed trip log (`Distance_log_1.xlsx`, 21 trips, 2016 to 2025, several vehicles). **Log 2** is the scanned trip sheets for one truck (`Distance_log_2.pdf`, 117 trips, January to June 2022).

## Summary

- **All five features the brief asks for are built:** fuel per km, cost per km, trips without nearby fuel, fuel against distance by jurisdiction, and daily, weekly and monthly trends.
- **The rebuilt quarterly IFTA return is the feature that matters most.** It shows where the money is. Disallowing the unsupported fuel credit adds $5,722; correcting the province split adds $47.
- **Ten more features test the main ways to underpay:** kilometres moved to a lower-tax province, fuel claimed with no travel or no receipt, and inflated distance.
- **Most features feed a rule or a model.** Cost per km, `fuel_nearby` and the monthly share columns (`bc_share_km`, `bc_share_fuel`) are for review only; no rule uses them yet.
- **Coverage depends on the log.** Log 2 has a province split and fuel entries, so the jurisdiction, trend and model features apply to it. Log 1 is matched to receipts trip by trip.

## How IFTA tax works, in one line

For each province: tax = (km driven there ÷ the fleet's km per litre − tax-paid litres bought there) × that province's rate. Kilometres decide where fuel is *used* and taxed. Receipts decide where tax was already *paid* and can be credited. Each feature below tests one side of that equation.

## Features requested in the brief

| Feature | Definition | Log | Table | Why it matters for IFTA |
|---|---|---|---|---|
| **Fuel per km** | `l_per_100km` per month and quarter. `fuel_per_km_since_fill` per trip: litres bought ÷ km since the previous fill. | 2 | `gold_trends`, `gold_ifta_quarters`, `gold_trips` | Fuel economy turns kilometres into taxable litres for every province. Too little fuel for the distance means missing fuel or inflated km. Too much means fuel bought for other vehicles. By day or week, L/100 km swings with when the tank was filled (0 to 253), so only monthly and quarterly values are read. |
| **Cost per km** | Receipt total ÷ distance of the matched trip | 1 | `gold_transactions.cost_per_km` | A cheap fill against a long trip can't be the truck's only fuel: Caledon to Red Deer, $40.83 for 3,250 km. It exists for the 10 matched gasoline receipts only, because the matched diesel receipts have no total. For review only. |
| **Trips without nearby fuel** | Log 1: `fuel_nearby` = a receipt matched to the trip. Log 2: `km_since_last_fill` against the range of a full tank. | 1, 2 | `gold_trips` | Driving past a tank's range with no fuel recorded means fuel is missing from the log. On Log 2, `fuel_nearby` counts the carrier's own sheet entries and is true for 115 of 117 trips, so it can't tell trips apart; the tank-range test is the one that works. |
| **Fuel against distance by jurisdiction** | `bc_share_km` (share of km in BC) against `bc_share_fuel` (share of fuel bought in BC) per period | 2 | `gold_trends` | Fuel bought in a province is credited there, so the gap between the two shares is the BC tax the carrier owes. A gap is normal: here it ran from 0.04 to 0.21 a month, and was already there in Q1, before Alberta stopped taxing fuel. The risk is not the gap but whether the bought fuel is real: no Log 2 litre has a receipt. |
| **Daily, weekly, monthly trends** | Trips, km, fuel and BC share per day, ISO week and month (150 rows) | 2 | `gold_trends` | Finds periods that break the pattern, e.g. April 2022 at 46.3 L/100 km against 52.8 to 58.1 in the other five months. Six months is too short to show seasonality. |

## The rebuilt IFTA return

| Feature | Definition | Table |
|---|---|---|
| Fuel used per province | km in the province × the quarter's L/km from the log itself | `gold_ifta_quarters` |
| Tax per province | (fuel used − litres bought there) × the quarter's rate from the IFTA tax matrix. The litres bought are the sheets' own fuel entries; no receipt supports them. | `tax_bc_logged`, `tax_ab_logged` |
| Tax on realistic routes | The same, with flagged trips moved to the BC km of a realistic route | `tax_bc_est`, `tax_ab_est` |
| Tax effect of the split | Realistic minus logged | `net_tax_understated` |
| Scenarios | Credit disallowed; IFTA's 4.0 mpg default with no credit | `analysis/ifta_scenarios.py` |

Results for the Log 2 truck, Q1 and Q2 2022: tax owed as logged is $1,097. Disallowing the credit makes it $6,819 (+$5,722: Alberta $3,188, BC $2,534). The 4.0 mpg default makes it $7,510. The split's effect is −$21.69 in Q1 and +$68.05 in Q2. 550 of the 100,110 km sit on 3 trips whose split doesn't add up, and are assigned to no province.

## Features added for this audit

| Feature | Definition | Log | Why it matters for IFTA | Used by |
|---|---|---|---|---|
| `est_km`, `km_vs_est` | Road distance of the realistic route closest to the logged one; logged ÷ estimated | 1, 2 | Inflated distance makes fuel economy look better and moves taxable fuel into whichever province the extra km are logged in | Rule; model |
| `est_km_bc`, `bc_km_diff`, `split_direction` | Expected BC km = BC share of the realistic route that best fits the logged split × logged distance. The difference is logged minus expected. | 2 | Kilometres moved out of the higher-tax province lower the tax owed there. The direction separates possible intent (BC under-reported) from clerical slips (BC over-reported). | Rule |
| `tax_impact_cad` | −`bc_km_diff` × the quarter's L/km × (BC rate − AB rate) | 2 | Puts a dollar value on each flagged split, so cases can be ranked | Risk score |
| `bc_share`, `split_gap_share` | BC km ÷ total; \|`bc_km_diff`\| ÷ total | 2 | Lets the models compare trips of different lengths | Model |
| `odometer_gap_km` | Start odometer minus the previous trip's end, in odometer order | 1, 2 | A gap of more than 1 km is driving that wasn't logged. Gaps over 1,000 km or below zero are treated as a different vehicle; overlapping ranges are caught by a separate duplicate-odometer check. | Rule |
| `km_that_day` | All km logged on one date in the same log | 1, 2 | Over 1,300 km on one date is more than one driver can legally drive in 13 hours (SOR/2005-313). It could also be a team of two, or a trip logged on one line over several days, so it is a question for the carrier. | Rule; model |
| `route_z_distance`, `route_z_bc_share` | Robust z-score against the same route on other days (at least 4 trips) | 2 | The same route should look the same each time. Outliers catch inflation that a fixed tolerance misses. | Rule; model |
| `matched_txn_ids`, `match_rule`, `km_from_route` | Receipt linked to a trip if the station is within 60 km of the straight lines between its stops and within 1 day. If not, a date one misread digit away, or (for an unreadable date) the same place and year with only one candidate trip. | 1 | Fuel must be bought where the truck was. No match means fuel with no travel. The match rule is stored so a weak link is visible. | Rule |
| `fuel_coverage_of_trip` | Receipt litres ÷ litres the trip needs at the NRCan heavy-truck average (39.5 L/100 km) | 1 | Shows whether a receipt could be the truck's only fuel: 4% for the Caledon trip (matched by place and year only) | Rule |
| `cluster`, `cluster_label` | k-means group on distance and BC share; the label describes the group's median trip, not each trip | 2 | Compares each trip with trips of the same kind | Model |

## Checks built on these features

| Check | Feature | Threshold | Severity |
|---|---|---|---|
| Fuel claimed without receipts | Log fuel entries, matched receipts | A log records fuel and no receipt covers its period | High |
| Fuel with no trip | `matched_trip_id` | No trip within 60 km and 1 day of the station | High for diesel, medium for gasoline |
| Province split implausible | `bc_km_diff` | More than 100 km *and* more than 10% of the trip off, on every realistic route | High if BC is under-reported, medium if over |
| Distance implausible | `km_vs_est` | More than 25% *and* 40 km off | Medium; low for short or multi-stop trips |
| Unlogged distance | `odometer_gap_km` | 1 to 1,000 km | Medium |
| Location jump | Consecutive trips | Next origin over 50 km from the last destination with no odometer change | Medium |
| Several vehicles in one log | Odometer over time | Readings go backwards between dated trips | Medium |
| Driving hours | `km_that_day` | Over 1,300 km; over 1,150 km | High; low |
| Fill larger than the tank | `fuel_litres` | Over 1,200 L in one entry | Medium |
| Fill larger than use | `fuel_litres`, `km_since_last_fill` | Over 400 L more than could have been burned | Medium |
| No fuel beyond tank range | `km_since_last_fill` | Beyond a 1,200 L tank at the log's own L/km | Medium |
| Fuel far below need | `fuel_coverage_of_trip` | The trip's only receipt covers under 25% of its need | High under 10%, medium otherwise |
| Gasoline purchase | `fuel_type` | Any gasoline; fills under 150 L are described as car-sized | Medium |
| Receipt date likely misread | `match_rule` | Receipt and trip dates differ by one commonly misread digit | Medium (extraction) |
| Monthly fuel economy | `l_per_100km` | Outside 57.6 ± 5 (NRCan B-train) | Medium |
| Same-route outlier | `route_z_*` | Robust z above 3.5, and more than 15% off the route's median km or 50 BC km off its median | Low |
| Anomaly vote | Model features | 2 of 3 models in their top 5% | Low |

All thresholds: [data_quality.md](data_quality.md#thresholds-and-assumptions).

## Fuel-economy baselines

| Baseline | Used for | Why |
|---|---|---|
| The log's own L/km per quarter | The rebuilt return | That is how IFTA computes taxable fuel |
| 57.6 ± 5 L/100 km (NRCan B-train) | Log 2's monthly check | Log 2 runs at about 53 L/100 km, which fits a B-train, not a single trailer |
| 39.5 L/100 km (NRCan heavy-truck average) | Single receipts against a trip | A conservative need; it is applied even to gasoline fills |
| 4.0 mpg (about 58.8 L/100 km) | A scenario | IFTA's default when records are inadequate |

## How features feed the models

| Method | Features | Output |
|---|---|---|
| Isolation Forest and LOF | `distance_km`, `bc_share`, `km_vs_est`, `split_gap_share`, `fuel_litres`, `fuel_per_km_since_fill`, `km_that_day`, `route_z_distance`, `route_z_bc_share` | Anomaly votes |
| k-means | `distance_km`, `bc_share` | Behaviour groups and distance from the group centre |

Missing values are set to 0 before scaling, and `km_vs_est` to 1.0 ("as expected"). So a value that wasn't tested looks like one that passed. Features are then scaled by median and interquartile range, so a few extreme trips don't dominate.

## Reference data

| File | Contents | Source |
|---|---|---|
| `reference/ifta_tax_rates.csv` | Diesel rates per province and quarter, in CAD/L | IFTA tax matrix (iftach.org) |
| `reference/benchmarks.yaml` | Fuel economy, driving limits, tolerances, tank size | NRCan report 7607 and SOR/2005-313. The tank size, road factors and tolerances are assumptions and are marked as such. |
| `reference/places.csv` | Every place named in the evidence, with province and approximate coordinates | Names from the evidence; coordinates to verify against the NRCan place-name database |
| `reference/border_crossings.csv` | Main AB-BC highway crossings (Yellowhead Pass, Hwy 2, Kicking Horse Pass and others) | Highway network |

## Not built yet

- **Vehicle eligibility.** IFTA covers vehicles with two axles over 26,000 lb (11,797 kg), three or more axles, or a combination over 26,000 lb. Today the only signal is the gasoline-purchase flag and the fill size.
- **Receipt time against trip time:** receipts have times, but the logs have no start or end times.
- **Price per litre against the market price** for that day and place, to spot altered receipts.
- **Fuel by province against receipts:** a check that every litre credited in a province has a receipt there.

## Limits

- **Road distances are estimates** from coordinates and road factors, not a routing engine.
- **Log 1 has no province split,** so its jurisdiction features are empty.
- **No vehicle IDs:** each log is assumed to be one vehicle. Log 1 breaks that assumption and is flagged for it.
