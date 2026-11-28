# ifta-audit

Turns IFTA audit evidence (fuel receipts, a typed trip log and scanned trip sheets) into traceable tables, data-quality flags, a confidence score for every record and a ranked list of audit cases. It runs on AWS, and the same code runs locally.

Case study for the Government of Alberta, Data Scientist (IFTA evidence extraction, normalization, analytics and ML).

![Architecture](docs/figures/architecture.png)

**On AWS:** deployed with SAM and run end to end in `us-east-2` on the case evidence (3 files, 24 documents, 21 OCR pages). S3 (SSE-KMS, versioned, TLS only) → EventBridge → Step Functions → Lambda (ingest, Textract) → Glue jobs (silver, gold) → Glue crawlers → Athena, with one IAM role per step. It runs in `us-east-2` because my individual AWS account is fixed to that region. Production would run in an organization account in `ca-central-1`, so Alberta tax data stays in Canada. Design, scaling to 100M files and future state: [aws_design.md](docs/aws_design.md).

## Results

The evidence: 14 fuel receipt photos (`Fuel_Invoices.docx`); **Log 1**, a typed trip log covering 2016 to 2025 (`Distance_log_1.xlsx`); and **Log 2**, 7 scanned monthly trip sheets for one truck, January to June 2022 (`Distance_log_2.pdf`).

**Top 3 to audit** ([findings](docs/findings.md)):

1. **Log 2 truck:** its sheets record 52,871 L of fuel, and no receipt supports it. That is $5,722 of unsupported credit ($3,188 for Alberta, $2,534 for BC), plus kilometres moved out of BC on one trip.
2. **Two Log 1 trips with identical odometer readings four years apart,** each backed by a receipt with the same litres, price and total. No tax is quantified, but copied evidence puts the whole package in doubt.
3. **1,257 L bought in Wainwright and Vermilion** in September 2022 with no travel recorded. It is $0 only because Alberta's fuel tax rate was $0 from April 2022, but fuel with no trips still points to kilometres that weren't reported.

**Also worth opening:** Log 1 row 18 logs 3,250 km from Caledon, ON to Red Deer, AB on one date, with a 46 L gasoline receipt. It scores higher than case 3, but it is the same kind of problem as case 2.

| Measure | Result |
|---|---|
| Method | Rules and route checks find the cases. Three unsupervised models (Isolation Forest, Local Outlier Factor, k-means) vote as a second check; they found no trip the rules missed. The top 3 holds in 14 of 16 weight changes tested. |
| Confidence | Every record is scored 0–100 on four factors: 133 High, 18 Medium, 4 Low. The 22 Medium or Low records need their reading checked by a person. The score agrees with the band an LLM (large language model) set after reading each source document on 150 of the 155 records (a sanity check, not an independent validation). |
| Records | 172 extracted: 17 fuel transactions, 21 typed trips, 134 scanned trip rows. 155 remain after removing a page that was scanned twice. |
| Lineage | 1,486 extracted values, each linked to its source text and its position on the page or spreadsheet cell |
| Flags | 223: 88 reading (extraction), 68 business, 67 context, with the duplicate page left out. 47 records carry a business flag; the auditor sees them at any confidence. |

## Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Architecture diagram, components, data flow | [architecture.png](docs/figures/architecture.png), [aws_design.md](docs/aws_design.md) |
| 2 | Code, notebooks, SQL | [src/](src/), [aws/](aws/), [template.yaml](template.yaml), [notebooks/](notebooks/) (the six Athena queries are in `audit_queries.ipynb`) |
| 3 | Data quality assessment | [data_quality.md](docs/data_quality.md) |
| 4 | ML-ready dataset: schema, lineage, confidence | [dataset.md](docs/dataset.md), [data_dictionary.csv](docs/data_dictionary.csv), [confidence_scoring.md](docs/confidence_scoring.md) |
| 5 | Feature engineering | [features.md](docs/features.md) |
| 6 | Analytics and ML results | [findings.md](docs/findings.md), [anomaly_detection.ipynb](notebooks/anomaly_detection.ipynb) |
| 7 | Executive briefing | Presentation slides (`ifta-audit.pptx`, sent with this submission); interactive dashboard: [dashboard.html](docs/dashboard.html) (download and open in a browser; it works offline); one-page version: [findings summary](docs/findings.md#summary) |
| 8 | Top 3 to audit, with justification | [findings.md](docs/findings.md#top-3-to-audit-first) |
| | AWS choices, 10K to 100M scaling, future state | [aws_design.md](docs/aws_design.md) |

## Where the brief's questions are answered

| Question | Section |
|---|---|
| How is a flagged record explained to an auditor? | [findings: two records explained](docs/findings.md#two-records-explained-for-an-auditor) |
| How are conflicting values handled? | [data_quality: which source wins](docs/data_quality.md#conflicting-values-which-source-wins) |
| Extraction error or business anomaly? | [data_quality](docs/data_quality.md#extraction-error-or-business-anomaly) |
| How is confidence scored? | [confidence_scoring.md](docs/confidence_scoring.md) |
| Who reviews which records? | [confidence_scoring: who reviews what](docs/confidence_scoring.md#who-reviews-what) |
| What happens at 100 million files? | [aws_design: scaling](docs/aws_design.md#scaling-from-10k-to-100m-files) |
| What would come next with a team? | [aws_design: future state](docs/aws_design.md#future-state-6-months-and-a-team) |
| Limitations | [findings](docs/findings.md#limitations), [data_quality](docs/data_quality.md#limits) |

## Run it locally

No AWS account is needed. Saved Textract output in `data/bronze/` is reused, and DuckDB stands in for Athena. Tested with Python 3.13 (3.13.5).

```bash
python3.13 -m venv .venv
source .venv/bin/activate                # Windows: .venv\Scripts\activate
pip install -r requirements.txt jupyter
python run_pipeline.py --mode local      # writes data/silver/ and data/gold/; MLflow runs go to mlflow.db
pytest                                   # 15 tests
python analysis/build_dashboard.py       # rebuilds docs/dashboard.html from the tables
```

- **Notebooks** are saved with their outputs, so they can be read on GitHub without running anything. `audit_queries.ipynb` runs the six audit queries and rebuilds the tables if they're missing. `anomaly_detection.ipynb` needs the pipeline to have run first.
- **MLflow:** `mlflow ui --backend-store-uri sqlite:///mlflow.db` shows every model run.
- **Options:** `--steps silver,gold` reruns part of the pipeline. `--live-textract` calls Textract for documents with no saved output, and needs AWS credentials.
- **Checks on the results:** `analysis/ranking_sensitivity.py` tests the top 3 against changed weights. `analysis/ifta_scenarios.py` recomputes the tax with the credit disallowed and at IFTA's 4.0 mpg default. `analysis/compare_confidence_schemes.py` compares ten confidence-weighting schemes. All three only read the tables.

## Run it on AWS

Requires the AWS CLI, the SAM CLI, `zip`, and Python 3.13 on the PATH, with credentials for the target account.

```bash
sam build && sam deploy          # creates the ifta-audit stack (settings in samconfig.toml)
scripts/publish.sh               # uploads the code package, reference data and dashboard
scripts/load_evidence.sh         # uploads the 3 evidence files, 3 minutes apart; each upload starts a run
```

Follow each run in Step Functions (`ifta-audit-pipeline`), then query the tables in Athena (workgroup `ifta-audit`, database `ifta_audit`, six saved queries). To remove the stack, empty the bucket including all object versions (console: Empty), then run `sam delete`.

**Read-only access for the panel:** a private link in the submission email. It opens the dashboard, stored in S3, and the dashboard's **AWS console** button opens a one-hour, read-only console session.

## Code map

| Path | What it does |
|---|---|
| `run_pipeline.py` | Entry point for local runs: ingest → extract → silver → gold |
| `src/ifta_audit/ingest.py` | Registers each file with its SHA-256; takes the receipt images out of the Word file and renders the PDF pages (bronze) |
| `src/ifta_audit/extract/` | `textract.py` calls AnalyzeExpense and AnalyzeDocument (tables); `spreadsheet.py` reads Excel cell by cell, formulas included |
| `src/ifta_audit/silver/` | Parses each document type, standardizes dates and places, runs single-record checks, scores confidence, and writes the 4 silver tables |
| `src/ifta_audit/gold/` | `features.py`: route, fuel and sequence features and rules. `detect.py`: z-scores and the three anomaly models. `risk.py`: risk points and audit cases. `aggregates.py`: trends and the rebuilt IFTA return. |
| `src/ifta_audit/handlers.py` | Lambda entry points for ingest and extract |
| `src/ifta_audit/storage.py`, `config.py` | One storage interface for S3 and local folders, plus the mode settings |
| `aws/glue_job.py` | Glue entry point that runs the silver or gold step |
| `aws/reviewer_link/app.py` | Read-only console link for reviewers |
| `template.yaml`, `statemachine/`, `samconfig.toml` | All AWS resources (SAM), the Step Functions workflow and the deploy settings |
| `scripts/` | `publish.sh` uploads code and reference data; `load_evidence.sh` uploads the evidence |
| `reference/` | Tax rates, places, border crossings, benchmarks, the visual review of handwriting, confidence review labels |
| `analysis/` | Confidence-scheme comparison, ranking sensitivity, tax scenarios, data dictionary generator |
| `notebooks/` | Audit queries on DuckDB, and the anomaly-detection walkthrough |
| `tests/` | Confidence caps, receipt matching, province split |
| `docs/` | The reports listed above, the data dictionary and the figures |
| `data/` | `raw/`: evidence as received. `bronze/`: saved extraction output. `silver/` and `gold/` are generated and not committed. |

## Assumptions

- The package is one carrier's audit file. Log 2 is one vehicle. Log 1 holds several vehicles and is checked trip by trip.
- Log 1 dates are day-first, as the matching receipts confirm.
- Road distances are estimated from a place list and road factors, with tolerances.
- Highlights and red marks on Log 2 are an earlier reviewer's notes, used as context only.
- The evidence is fictitious, masked or public, as stated in the invitation.
