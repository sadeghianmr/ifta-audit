# ifta-audit

Turns IFTA fuel-tax audit evidence (fuel receipts, a typed trip log and scanned trip sheets) into traceable tables, data-quality flags, a confidence score for every record, and a ranked list of cases to audit. It runs on AWS, and the same code runs on a laptop.

Case study for the Government of Alberta: Data Scientist, IFTA evidence extraction, normalization, analytics and ML. MohammadReza Sadeghian, 27 November 2026.

## Start here

| | |
|---|---|
| **[Open the AWS workspace ↗](https://53aegudguhoqjpuj4rxxluvdr40ubdlc.lambda-url.us-east-2.on.aws/?key=f95f4090-e9f3-11f1-90fb-027c8a5d6d21)** | Read-only. One page with the AWS console (each visit lasts one hour; open the link again for more), the dashboard, the slides and every deliverable PDF. No AWS account needed. |
| [Executive briefing](deliverables/7_executive_briefing.pdf) | One page: the cases to audit first, the money at stake, and how far the data can be trusted |
| [Slides](deliverables/ifta-audit_slides.pdf) | The presentation, as PDF |
| [Deliverables](deliverables/) | One short PDF per deliverable, written to read without opening any code |

![Architecture](docs/figures/architecture.png)

## Results

Evidence: 14 fuel receipt photos, **Log 1** (a typed trip log, 2016 to 2025) and **Log 2** (7 scanned monthly trip sheets for one truck, January to June 2022).

**Audit these three cases first:**

1. **Log 2 truck:** 52,871 L of fuel claimed and no receipt for any of it. That is **$5,722** of unsupported fuel tax credit (Alberta $3,188, BC $2,534), plus kilometres moved out of BC worth about $47.
2. **Copied evidence in Log 1 (rows 5 and 19):** the same odometer readings four years apart, each with an identical receipt. Small amounts, but it puts every receipt in doubt.
3. **Fuel with no travel:** 1,257 L bought in September 2022 with no trip recorded nearby, which points to kilometres that weren't reported.

Also worth opening: Log 1 row 18 (3,250 km in one day on a 46 L receipt).

| | |
|---|---|
| Records | 155 unique (138 trips, 17 fuel purchases) from 3 files and 24 documents |
| Traceability | 1,486 values, each with its source text; 1,472 also keep their exact position on the page |
| Confidence | 133 High, 18 Medium, 4 Low; 22 records need a person to check their reading |
| Flags | 223: 88 reading, 68 business, 67 context; 47 records carry a business flag |
| Method | Rules and route checks find the cases; three anomaly models confirm them. The top 3 holds in 14 of 16 weight changes. |

## Deliverables

| # | Deliverable | PDF | Full technical detail |
|---|---|---|---|
| 1 | Solution architecture, scaling, future state | [PDF](deliverables/1_solution_architecture.pdf) | [aws_design.md](docs/aws_design.md) |
| 2 | Implementation | [PDF](deliverables/2_implementation.pdf) | [implementation.md](docs/implementation.md), [notebooks/](notebooks/), [src/](src/) |
| 3 | Data quality assessment | [PDF](deliverables/3_data_quality_assessment.pdf) | [data_quality.md](docs/data_quality.md) |
| 4 | ML-ready dataset | [PDF](deliverables/4_ml_ready_dataset.pdf) | [dataset.md](docs/dataset.md), [confidence_scoring.md](docs/confidence_scoring.md), [data_dictionary.csv](docs/data_dictionary.csv) |
| 5 | Feature engineering | [PDF](deliverables/5_feature_engineering.pdf) | [features.md](docs/features.md) |
| 6 | Analytics and ML results | [PDF](deliverables/6_analytics_ml_results.pdf) | [findings.md](docs/findings.md), [anomaly_detection.ipynb](notebooks/anomaly_detection.ipynb) |
| 7 | Executive briefing | [PDF](deliverables/7_executive_briefing.pdf) | [dashboard.html](docs/dashboard.html) (interactive; download and open in a browser), [slides](deliverables/ifta-audit_slides.pdf) |
| 8 | Audit prioritization | [PDF](deliverables/8_audit_prioritization.pdf) | [findings.md](docs/findings.md#top-3-to-audit-first) |

## Run it on a laptop

No AWS account needed: saved OCR output is reused, and DuckDB stands in for Athena. Tested with Python 3.13.

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt jupyter
python run_pipeline.py --mode local      # builds data/silver/ and data/gold/
pytest                                   # 15 tests
```

The notebooks are saved with their outputs, so they can be read on GitHub without running anything.

## Run it on AWS

Needs the AWS CLI, the SAM CLI and credentials for the target account.

```bash
sam build && sam deploy        # creates the ifta-audit stack
scripts/publish.sh             # uploads the code, reference data, dashboard and PDFs
scripts/load_evidence.sh       # uploads the 3 evidence files; each upload starts a run
```

Runs appear in Step Functions (`ifta-audit-pipeline`); the tables are queried in Athena (workgroup `ifta-audit`, six saved queries). The demo runs in `us-east-2` because my individual AWS account is fixed to that region; production would run in `ca-central-1`, so Alberta tax data stays in Canada.

## Code at a glance

| Folder | What it holds |
|---|---|
| `src/ifta_audit/` | The pipeline: `extract/` reads the evidence, `silver/` cleans, checks and scores each record, `gold/` builds features and audit cases |
| `aws/`, `template.yaml`, `statemachine/` | Everything on AWS, defined in one template |
| `notebooks/` | The six audit queries, and the anomaly-detection walkthrough |
| `reference/` | Tax rates, places, thresholds |
| `tests/` | 15 automated tests |
| `docs/`, `deliverables/` | Full reports, data dictionary, dashboard, and the PDFs |

Folder-by-folder guide: [implementation.md](docs/implementation.md).

## Assumptions

- The package is one carrier's audit file. Log 2 is one truck; Log 1 mixes several vehicles and is checked trip by trip.
- Log 1 dates are day-first, as the matching receipts confirm.
- Road distances are estimated from a place list and road factors, not GPS.
- Highlights on Log 2 are an earlier reviewer's notes, used as context only.
- The evidence is fictitious, masked or public, as stated in the invitation.
