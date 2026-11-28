# AWS design, scaling and future state

## Summary

- **What is built:** a serverless, event-driven pipeline in `us-east-2`, defined in one SAM template (`template.yaml`). Uploading evidence to S3 starts it. It was deployed and ran end to end on the case data: 3 files, 24 documents, 21 OCR pages.
- **Built to prove the design, not the volume.** Each upload rebuilds every table, and the Glue jobs run pandas on a single node. That is fine for the case, but it stops working at a few hundred files.
- **The path to 100 million files keeps the same zones, steps and tables.** At each tier it changes how work is batched, how OCR is called, where the joins run and how storage is tiered. See [Scaling](#scaling-from-10k-to-100m-files).
- **OCR drives both cost and throughput.** Above 1M pages a month, the receipt and table readers cost $0.008 to $0.01 a page, so 100M files is about $1.6M to $2.0M at 2 pages a file, and 3.5 times that at the case's 7. Reading plain text first cuts this by about 75% ([tier 4](#tier-4-10m-to-100m-files)). The default quotas are as low as 1 receipt a second, so a quota increase is needed before go-live, not at the end.

Architecture diagram: [figures/architecture.png](figures/architecture.png).

## Data flow

1. **Land:** evidence is uploaded to `raw/` in the encrypted bucket. EventBridge sees the new object and starts Step Functions.
2. **Extract:** the `ingest` Lambda registers each file with its SHA-256, takes the images out of the Word file and renders the PDF pages. The `extract` Lambda sends images to Textract and reads the Excel log cell by cell. Output goes to `bronze/`.
3. **Normalize (clean):** the silver Glue job parses every document, standardizes values, runs single-record checks and scores confidence. Output goes to `silver/`.
4. **Detect:** the gold Glue job compares sources, builds features, runs the rules and the anomaly models, and builds the audit cases. Output goes to `gold/`.
5. **Serve (query):** two crawlers register the 13 tables in the Glue Data Catalog, and auditors query them in Athena.

**Zones:** `raw` = files as received; `bronze` = OCR output and page images; `silver` = cleaned, checked records; `gold` = features, flags and audit cases.

## What each service does and why

| Service | Role in ifta-audit | Why this one | Cost driver | How it scales |
|---|---|---|---|---|
| **S3** (object storage) | One bucket with zones `raw/`, `bronze/`, `silver/`, `gold/`, plus `reference/` and `athena-results/` | Cheap and durable; the native input for Textract, Glue and Athena | GB stored, requests | Storage classes and lifecycle rules |
| **KMS** (encryption keys) | Customer-managed key: SSE-KMS on all objects and Athena results, yearly rotation | The brief requires SSE-KMS. A customer key can be revoked, and its use is logged in CloudTrail. | $1 a month per key, plus requests (reduced by S3 bucket keys) | — |
| **IAM** (permissions) | One role per step, limited to the zones it reads and writes | Least privilege: a bug in one step can't touch another zone | Free | — |
| **EventBridge** (event routing) | A rule on "Object Created" under `raw/` starts the workflow | Reacts to new evidence; no polling | Per event | Feeds a queue from tier 1 |
| **Step Functions** (workflows) | Ingest → extract → silver → gold → both crawlers in parallel | Every run is visible step by step, with inputs, outputs and errors | $0.025 per 1,000 state transitions (Standard) | Map and Distributed Map; Express for high volume |
| **Lambda** (short functions) | `ingest` and `extract` | Short, bursty work with no servers | Per request and GB-second | 1,000 concurrent runs by default (new accounts start lower; raised on request) |
| **Textract** (OCR) | `AnalyzeExpense` for receipts, `AnalyzeDocument` (tables) for the scanned log | Returns a confidence for every value, which feeds the confidence score | Per page | Async jobs and quota increases |
| **Glue jobs** (serverless Spark) | `silver` and `gold` | The same Python runs locally and on AWS | $0.44 per DPU-hour | Today pandas runs on the driver only, so extra workers sit idle. PySpark from tier 2. |
| **Glue crawlers, Data Catalog** | Register the 13 tables | Athena needs no hand-written DDL | Per DPU-hour, with a 10-minute minimum per run | Replaced by Iceberg table metadata from tier 2 |
| **Athena** (SQL on S3) | Workgroup `ifta-audit`, six saved audit queries, encrypted results, 1 GB scan cap per query | Pay per query; SQL auditors can read | $5 per TB scanned | Partitions, column pruning, Iceberg |
| **CloudWatch** | Lambda and Glue logs, Athena query metrics | The standard place to debug a run | Log volume | Alarms and dashboards |
| **SAM** (infrastructure as code) | The whole stack in one template | Repeatable and reviewable | Free | — |

**Maintainability:** every resource is in one template. The same code runs locally and on AWS, and 15 tests cover the scoring, the receipt matching, the province split and the receipt parser's postal-code flag. There are no servers to patch. `sam deploy` plus `scripts/publish.sh` rebuilds the stack; the scripts assume `us-east-2`.

### Services in the brief that are not used, and why

- **SageMaker.** The three anomaly models train on 117 trips in under a second, so they run inside the Glue gold job with scikit-learn. A SageMaker job would add a container, a role and minutes of start-up for no gain at this size. It is the right tool from tier 3.
- **MLflow** runs locally and logs every model run: parameters, metrics, flagged trips and the git commit. It isn't installed on Glue, so AWS runs aren't tracked. At scale it moves to managed MLflow on SageMaker, so the team shares one tracking server.

## Security and access

- **Encryption:** every object and every Athena result uses the project's KMS key. A bucket policy refuses requests that don't use TLS.
- **Bucket:** public access is fully blocked and versioning is on. Overwritten versions are kept for 30 days and Athena results for 7.
- **Least privilege:** no pipeline role can write to `raw/`, and none can delete anything. Each step writes only its own zone.
- **Reviewer access:** a link opens a start page, served by a Lambda function, with the dashboard, the slides and the deliverable PDFs (read from S3) and links that each open a one-hour, read-only console session for the panel. The trade-off: the link works for anyone who has it, and the read-only role can see the raw evidence. That is acceptable only because the data is fictitious. Production would use IAM Identity Center with named users.
- **Region:** the demo runs in `us-east-2` because my individual AWS account was assigned that region at sign-up, and only an account in an AWS organization can change it. Production would run in an organization account in `ca-central-1`, to keep Alberta tax data in Canada.

## Known gaps in the current build

| Gap | Effect | Fix |
|---|---|---|
| Each upload starts a full run. The template allows one Glue run at a time, because runs share one `manifest.json`. | Uploads have to be spaced; `load_evidence.sh` waits 3 minutes between files | Batch runs and a DynamoDB registry (tier 1) |
| Glue jobs run pandas on the driver | Extra workers add cost but no speed | PySpark for gold (tier 2) |
| The Lambda steps retry, but Glue steps retry only when another run is active, and crawlers are started but not awaited | A failed Glue job stops the run with no alert | A `Catch` on every step → SNS, plus a CloudWatch alarm on failed executions |
| Overwritten versions expire after 30 days, and there is no Object Lock | Evidence could be lost after an overwrite | A separate raw-evidence bucket with Object Lock default retention (tier 1) |
| A rerun overwrites the gold partitions it writes, but doesn't clear the ones it no longer writes | Rows from an earlier run can stay in a table | Clear each table's prefix before writing, or use Iceberg overwrites (tier 2) |
| Saved Textract output is looked up by document ID, which comes from the file name | A changed file uploaded under the same name would reuse the old OCR | Key the saved output by SHA-256, through the tier 1 registry |
| 15 tests, only 2 of them on the parsers | A layout change in a new document could break parsing unnoticed | Parser tests on sample pages of each document type |

**Cost of one full run:** about $0.60. Textract is about $0.25 for the 21 pages. The two crawlers are about $0.30, because each has a 10-minute minimum. The Glue jobs cost a few cents. Reruns skip Textract for documents that already have saved output. Idle cost is a few dollars a month.

## Scaling from 10K to 100M files

### Assumptions

| Assumption | Value | Basis |
|---|---|---|
| Pages per evidence file | 2 for planning; **the case averages 7** (21 OCR pages in 3 files) | At 7, every OCR figure below is 3.5 times higher |
| Raw size | about 1 MB per file | Case files: 2.7 MB for 3 files |
| Bronze as built | about 2 MB per page: page image 1.6 MB, Textract JSON 0.37 MB | Measured on the 21 case pages; 15 times the size of raw |
| Arrival | 100M files over 5 years: about 55,000 files and 110,000 pages a day, or 1.3 pages a second, plus one-off backfills | Planning figure |
| Textract price | Receipts (AnalyzeExpense) $0.01 a page, $0.008 above 1M pages a month; tables $0.015, then $0.01; plain text (DetectDocumentText) $0.0015, then $0.0006 | AWS list price |
| Textract default quotas | `us-east-2`: receipts 1/s synchronous or 5 async starts/s; tables 10/s or 20 async starts/s; 100 async jobs at once. `ca-central-1`: receipts 1/s, tables 1/s, 100 async jobs. All can be raised. | AWS service quotas |

**The steady load (1.3 pages a second) already exceeds the default receipt quota.** Request about 10 receipts a second in the production region before go-live.

### Where each scaling question is answered

| Brief's question | Answer | Tier |
|---|---|---|
| Architecture changes | Batch runs, async OCR, PySpark, Iceberg, multi-account | 1 to 4 |
| Ingestion scale | SQS buffer, DynamoDB registry, Distributed Map | 1, 3 |
| Processing scale | Per-document Map steps, PySpark gold, incremental runs | 1, 2 |
| Lineage | `field_values` partitioned and sorted; per-case evidence export | 3, 4 |
| Query performance | Iceberg partitions, compaction, summary tables, scan limits | 2, 3 |
| Storage cost | Bronze lifecycle, Intelligent-Tiering, Deep Archive | 2 to 4 |

### Overview

| Tier | Files | What breaks first | Main change | OCR at list (2 pages/file) | Storage a month |
|---|---|---|---|---|---|
| **0. Built** | 3 (case) | Nothing at this size | — | $0.25 | < $1 |
| **1. Up to 10K** | 10,000 | One full run per upload; one run at a time; a single manifest | Batch runs, per-document parallel steps | about $200 | about $1 |
| **2. 100K to 1M** | 1,000,000 | pandas on one node; bronze grows to 4 TB; synchronous OCR quotas | Async Textract, PySpark gold, Iceberg, bronze lifecycle | about $18K | $115, or $25 with the bronze lifecycle |
| **3. 1M to 10M** | 10,000,000 | Workflow fan-out; a lineage table with billions of rows; one model for all carriers | Distributed Map, partitioned lineage, SageMaker | about $160K to $200K | about $250, falling as files age |
| **4. 10M to 100M** | 100,000,000 | OCR cost; backfill time; governance across teams | Cheaper OCR, quota plan, multi-account lake, archive tiers | $1.6M to $2.0M at 100M files; about $0.28M to $0.44M reading text first | about $2.5K, falling to a few hundred with archiving |

Storage assumes raw in S3 Standard at about $0.023 per GB-month, and bronze page images deleted after extraction from tier 2 on.

### Tier 1: up to 10K files (the brief's starting point)

**Breaks first:** each upload rebuilds everything, and only one run can go at a time.

- **Ingestion:** EventBridge sends new objects to an **SQS queue**. A scheduled Step Functions run takes one batch, for example every 15 minutes or when 500 files are waiting.
- **Registry:** a **DynamoDB** table keyed by SHA-256 replaces `manifest.json`. A file seen before skips OCR, but it is still registered for each submission and flagged as a duplicate, because a duplicate submission can be evidence in itself (see case 2 in [findings.md](findings.md)).
- **Extraction:** a Step Functions **Map** state runs extract for each document in parallel, capped to stay under the Textract quota.
- **Processing:** parsing is per document, so silver moves into the same Map, one Lambda per document. Gold stays one Glue job per batch.
- **Security and operations:**
  - Raw evidence moves to its own bucket with **Object Lock** default retention.
  - Carriers upload through presigned URLs with checksums, and GuardDuty Malware Protection scans uploads. CloudTrail data events log every read of raw.
  - A `Catch` on every step sends to **SNS**, and failed files go to a dead-letter queue.
- **Cost:** about $200 for OCR; everything else is a few dollars.

### Tier 2: 100K to 1M files

**Breaks first:** gold runs pandas on one node; bronze reaches about 4 TB, four times raw; synchronous OCR is capped by its quota.

- **Extraction:** **asynchronous Textract** (`StartExpenseAnalysis`, `StartDocumentAnalysis`). Completion notices go to SNS → SQS → a Lambda that stores the JSON. Raise the 100-job limit.
- **Skip OCR where possible:** born-digital PDFs and spreadsheets are read directly. Plain-text pages use the cheaper text detection. Only receipts and forms use the expense and table models.
- **Processing:** gold is rewritten in **PySpark**, so the Glue workers share the work. Runs process only new partitions.
- **Tables:** silver and gold move to **Apache Iceberg**, partitioned by quarter. Updates are safe, and table metadata replaces the crawlers.
- **Storage:** bronze page images are deleted after 30 days, since they can be rebuilt from raw, and Textract JSON is gzipped. Bronze drops from about 4 TB to about 0.1 TB.
- **Review:** **Amazon A2I** sends Low-confidence fields to a human queue, and the answers are kept as labels. At today's rate 14% of records need a person (22 of 155), which is at least 14M records at 100M files (more where a file holds several records), so the queue is ranked by dollars at stake × low confidence. Reviewers work from the top, and a random sample of the rest measures the error rate. An LLM on **Amazon Bedrock** can act as a second reader before that queue: for a Medium record whose only flags are reading flags, it compares the value with the page crop and saves a verdict and a reason as a flag, never a new value. A match is accepted, anything else goes to a person, and a sample of accepted records is re-checked. It must use a model hosted in `ca-central-1`, because cross-Region inference can send requests to US Regions. It is tested against reviewer labels before it clears anything. Neither the LLM nor A2I is built yet: 22 records need their reading checked today, so a person is faster.
- **Cost:** about $2K at 100K files and $18K at 1M for OCR; $25 to $115 a month for storage.

### Tier 3: 1M to 10M files

**Breaks first:** a single workflow can't track millions of items; `field_values` reaches billions of rows; one model for all carriers stops making sense.

- **Orchestration:** a Lambda writes batch manifests from the SQS queue to S3. A **Step Functions Distributed Map** runs over them, with up to 10,000 child workflows in parallel. The children are **Express** workflows with item batching: at $25 per million transitions for Standard against $1 per million requests for Express, this cuts orchestration cost from tens of thousands of dollars to hundreds.
- **Lineage:** `field_values` is partitioned by ingest month and sorted by `record_id`, so tracing one record reads a few files, not the whole table.
- **Queries:** summary tables for dashboards, separate Athena workgroups per team with scan limits, and compaction of small files.
- **ML:** **SageMaker Processing** jobs per carrier segment (fleet size, region), a model registry, and managed MLflow. Scores are written back to gold.
- **Storage:** raw moves to **S3 Intelligent-Tiering**. Its monitoring fee ($0.0025 per 1,000 objects a month, $25 at 10M objects) is small next to the savings once files age.
- **Cost:** about $160K to $200K for OCR; about $250 a month for storage.

### Tier 4: 10M to 100M files

**Breaks first:** OCR spend in the order of $1M or more; backfill time; many teams sharing one lake.


**OCR cost, the biggest lever.** As built, the receipt and table readers run on every page: about $1.6M to $2.0M for 200M pages. Four options cut it:

| Option | How it works | Cost, 200M pages |
|---|---|---|
| 1. Read text first | Plain text detection on every page ($0.0006 a page, about $120K). The receipt reader ($0.008) only where text detection isn't enough, 10 to 20% of pages ($160K to $320K). | about $0.28M to $0.44M, about 75% less |
| 2. Skip repeats | Fingerprint files (SHA-256) and images (a perceptual hash, which catches the same receipt photographed twice), so no receipt is read twice. Repeats are still registered, as in tier 1. | Depends on the share of repeats |
| 3. Digital first | Fleet-card and logbook (ELD) exports are read directly, with no OCR | Depends on the share sent digitally |
| 4. Risk first | Read only the returns that cheap checks select, for example 20% | about $60K to $90K, with option 1 |

At 7 pages a file, as in the case, every figure is 3.5 times higher.

- **Backfill:** at the `ca-central-1` defaults (about 2 pages a second with synchronous calls), 200M pages would take about 3 years. At 50 pages a second, it takes about 46 days. Plan the backfill with raised quotas and a fixed daily budget.
- **Tables:** Iceberg on **S3 Tables** (managed compaction), partitioned by quarter plus a hash bucket of the carrier. S3 Tables keeps one snapshot for 120 hours by default, so either set snapshot retention to cover the appeal period, or export each case's evidence rows to an Object-Locked file with the snapshot ID. The export is simpler.
- **Governance:** separate accounts for ingestion, processing and analytics under AWS Organizations, with **Lake Formation** permissions per role (auditor, analyst, admin).
- **Retention:** closed audit years move to **Glacier Deep Archive**, about $0.001 per GB-month: roughly $100 a month per 100 TB, against about $2,300 in Standard. A restore takes 12 to 48 hours, so open appeals stay in a faster tier.
- **Other costs at 100M files:**
  - S3 requests: about 500M writes, roughly $2.5K.
  - Lifecycle transitions to Deep Archive: about $5K.
  - Intelligent-Tiering monitoring: about $250 a month.
  - Glue and Athena: in the thousands a year, kept down by incremental runs and partition pruning.

  All of these are small next to OCR.
- **Throughput:** 55,000 files a day is well within Lambda, Step Functions and Glue limits. The constraints are Textract quotas and cost.

### Alternatives considered

| Option | When it would win | Why not chosen |
|---|---|---|
| Amazon Bedrock Data Automation for extraction | Varied document types with no fixed layout | Harder to explain a value's origin to an auditor; Textract gives a confidence and a position for every value |
| Open-source OCR (e.g. Tesseract, PaddleOCR) on Spot instances | Above about $1M a year of OCR, for plain-text pages | More to run and tune; weaker on receipts |
| EMR Serverless or ECS Fargate for the pandas steps | Before the PySpark rewrite | Glue keeps one service and one catalogue; the rewrite is needed at tier 2 anyway |

## Future state: 6 months and a team

Close the known gaps, run a pilot in Canada, then scale.

| Phase | Work |
|---|---|
| Today | The [known gaps](#known-gaps-in-the-current-build): no alert when a run fails, one run at a time, reruns can keep old rows, OCR output keyed by file name, few parser tests |
| Months 1 to 3: pilot | Privacy impact assessment; `ca-central-1`, with data handled as Protected B; named users only (IAM Identity Center); locked, logged storage (Object Lock, CloudTrail). The pilot measures review time and hit rate. |
| Months 4 to 6: scale | Alerts and automated deploys; batches and asynchronous OCR; Spark and Iceberg tables; the LLM and A2I review queue; GPS or logbook (ELD) data; models trained on outcomes |

**Proposed team:** 2 data engineers, 1 ML engineer and a part-time auditor. **Reuse:** a new document type needs only a parser, its rules and a list of its fields.

| Goal | What to build |
|---|---|
| **Accuracy** | A2I review of Low-confidence fields, with the answers used to calibrate the confidence weights and risk points. Real routing (Amazon Location Service) instead of the place list and road factors. |
| **Reliability** | Tier 1 batching, failure alerts, a dead-letter queue, data-quality rules on every table (Glue Data Quality), and CI/CD from GitHub to `sam deploy` with the tests on every change |
| **Scalability** | Tiers 2 and 3: async Textract with raised quotas, PySpark gold, Iceberg. Load-test with a synthetic 1M-file package before going live. |
| **Governance** | `ca-central-1`; data handled as Protected B for real taxpayer data; Macie scans of raw for card and personal numbers; card numbers masked in silver; VPC endpoints for S3 and Textract; Object Lock; Lake Formation; IAM Identity Center |
| **Audit effectiveness** | An auditor dashboard with case, evidence and lineage on one screen. Compare each carrier's filed return with the rebuilt one. Bring in ELD/GPS data so distance and province splits are measured, not estimated. Once outcomes exist, train a supervised risk model and report how many of the top-N cases led to an assessment. |
| **Automation** | Automatic batch runs, retraining on a schedule, routing of Low-confidence fields to review, and a monthly cost report by stage, using the `project` tag |
