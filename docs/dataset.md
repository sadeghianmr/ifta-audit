# ML-ready dataset

## Summary

- **13 Parquet tables:** 4 in silver (clean records with lineage) and 9 in gold (features, flags, cases).
- **The modelling table is `gold_trips`:** one row per unique trip. It has 138 rows (21 from Log 1, 117 from Log 2) and 78 columns: values as recorded, confidence, route and fuel features, and model scores. The model features and scores exist only for the 117 Log 2 trips (2022 Q1 and Q2).
- **An auditor can open any flagged trip and see the exact cell or scan area each value came from.** A trip or transaction ID leads to `silver_field_values` (raw text, position on the page or spreadsheet cell, OCR confidence), then to the bronze page image and Textract JSON, and to the raw file with its SHA-256.
- **Every column is documented** in [data_dictionary.csv](data_dictionary.csv): type, share filled, an example and its meaning (313 columns). Regenerate it with `python analysis/data_dictionary.py`.
- **No labels yet.** Flags and cases can serve as weak labels until real audit outcomes exist.
- **The same tables exist in both modes:** in Athena (database `ifta_audit`, tables prefixed `silver_` and `gold_`), or in DuckDB locally over `data/silver` and `data/gold`. To rebuild them, run `python run_pipeline.py --mode local`.

## Tables

| Table | Grain | Rows | Key | Use |
|---|---|---|---|---|
| `silver_trips` | One trip row as recorded | 155 | `trip_id` | Clean trips with confidence. The 17 rows on the duplicate page carry `duplicate_of`. |
| `silver_transactions` | One fuel purchase | 17 | `transaction_id` | Clean receipts and statement lines with confidence |
| `silver_field_values` | One reading of one field | 1,486 | none; one row per reading | Lineage: raw text, value, location, OCR confidence. `selected = true` (1,424 rows) marks the reading that was used. |
| `silver_dq_flags` | One finding on one record | 184 | `flag_id` | Single-record checks (EXT, BUS, CTX) |
| `gold_trips` | One unique trip | 138 | `trip_id` | **Modelling table:** features, route estimates, model scores |
| `gold_transactions` | One fuel purchase | 17 | `transaction_id` | Linked to a trip, with cost per km and fuel coverage |
| `gold_risk_flags` | One cross-source or model finding | 52 | `flag_id` | Route, fuel, sequence and model findings |
| `gold_record_risk` | One record with business findings | 50 | `record_id` | Risk points weighted by confidence |
| `gold_audit_cases` | A group of linked records | 15 | `case_id` | What an auditor opens |
| `gold_audit_priorities` | One case per kind of problem | 3 | `priority` | Top 3 to audit first |
| `gold_ifta_quarters` | Log × quarter (Log 2 only) | 2 | `source_doc` + `quarter` | IFTA return rebuilt, as logged and on realistic routes |
| `gold_trends` | Log × day, week or month (Log 2 only) | 150 | `source_doc` + `grain` + `period` | Distance, fuel and BC share over time |
| `gold_trip_clusters` | Behaviour group | 4 | `cluster` | k-means groups with plain labels |

`vehicle_id` is empty in both logs, so grains are per log, not per vehicle. Every table carries the `run_id` of the run that wrote it, except `gold_trends`.

**IDs that are not records:** a few flags are about a whole log, page or month rather than one record, e.g. `distance_log_1` (several vehicles), `distance_log_2#p6` (the duplicate page) or `distance_log_2:2022-04` (April's fuel economy). There are 9 in `silver_dq_flags`, 3 in `gold_risk_flags` and 3 in `gold_record_risk`.

## Joins

| From | To | On |
|---|---|---|
| `gold_trips`, `gold_transactions` | `silver_field_values` | `trip_id` or `transaction_id` = `record_id` |
| `gold_trips` | `gold_transactions` | `gold_transactions.matched_trip_id` = `trip_id` (one trip can have several; `gold_trips.matched_txn_ids` lists them, separated by `; `) |
| Any record | `silver_dq_flags`, `gold_risk_flags` | `record_id` |
| `gold_audit_cases` | Records | `records` is a `; `-separated list of IDs. A few entries are not records but a log or a month (e.g. `distance_log_2:2022-04`, a monthly fuel-economy finding). |
| `silver_field_values.doc_id`, `silver_trips.doc_id`, `silver_transactions.doc_id` | `bronze/manifest.json` | `doc_id` |
| `gold_trips.cluster` | `gold_trip_clusters` | `cluster` |
| `gold_trips` (`source_doc`, `quarter`) | `gold_ifta_quarters` | `source_doc`, `quarter` |
| `gold_trips.prev_trip_id` | `gold_trips` | `trip_id` (previous trip by odometer) |
| `silver_trips.duplicate_of` | `silver_trips` | `trip_id` (the original row of a duplicate page) |
| `gold_audit_priorities.case_id` | `gold_audit_cases` | `case_id` |
| `silver_trips`, `silver_transactions` | `gold_trips`, `gold_transactions` | Same keys; gold adds features and drops the duplicate page |

## Storage and partitioning

- **Format:** Parquet, Snappy-compressed.
- **Partitions:** `gold_trips` is partitioned by `source_doc` and `year`, and `gold_transactions` by `year`. Undated records go to `year=unknown`.
- **At this size, partitions add little:** Log 1's 21 trips are spread over 8 small partitions. Year was chosen because Log 1 spans 2016 to 2025; silver is not partitioned. At volume, tables move to Iceberg partitioned by quarter, with files compacted to 128 to 512 MB ([aws_design.md](aws_design.md#scaling-from-10k-to-100m-files)).
- **Query cost:** Parquet lets Athena read only the columns a query names. The `ifta-audit` workgroup stops any query that would scan more than 1 GB.

## Lineage

The chain differs by source type:

| Source | Raw file | Bronze | `location` in `field_values` |
|---|---|---|---|
| Fuel receipts | `raw/Fuel_Invoices.docx` | `bronze/documents/fuel_invoices/imgNN.*` (image taken out of the Word file) and `bronze/textract/fuel_invoices/imgNN.analyze_expense.json` | `p1 bbox=x,y,w,h` (fractions of the page), or `text` for the 14 values found by text rules |
| Log 1 | `raw/Distance_log_1.xlsx` | `bronze/spreadsheet/distance_log_1.json` (every sheet and cell, with the file's SHA-256) | `sheet!cell`, e.g. `commercial_driving_log_ifta_odo!C19` |
| Log 2 | `raw/Distance_log_2.pdf` | `bronze/documents/distance_log_2/pN.png` (page image) and `bronze/textract/distance_log_2/pN.analyze_document_tables.json` | `pN table rR cC bbox=...`: page, table cell and position |

- **`bronze/manifest.json`** registers all 24 documents with, among other fields, `doc_id`, `key`, `sha256`, `size_bytes`, `kind`, `parent_id` and `position` (where an image or page sits in its parent file), `duplicate_of` and `run_id`.
- **`method`** says how each value was obtained, e.g. `expense:summary:INVOICE_RECEIPT_DATE`, `textract:tables`, `xlsx:formula_cached_value`.
- **`confidence`** in `field_values` is Textract's. It is empty for the 117 spreadsheet values, which are typed rather than read, and for 14 receipt values found by text rules (`expense:text_regex`, `expense:text_keyword`) rather than by a Textract field.
- **`run_id`** is the Step Functions execution name on AWS and a UTC timestamp locally. When MLflow is installed, the model run is tagged with the same ID (`pipeline_run_id`), together with the git commit. The reference files and their versions are not yet recorded per run.
- **Evidence retention:** raw files are versioned in S3, but overwritten versions expire after 30 days. Production evidence needs Object Lock ([aws_design.md](aws_design.md#known-gaps-in-the-current-build)).

Athena saved query *5 trace a record to the source* lists every value of one record next to its raw text and location. It ships set to the Agassiz to Hinton trip; change the ID to trace another record.

## Confidence fields

| Field | Meaning |
|---|---|
| `confidence` | 0–100: can the values be trusted to match the document? (In `silver_field_values`, `confidence` is Textract's confidence for one value, not the record's.) |
| `confidence_band` | High (80+), Medium (60–79), Low (below 60) |
| `conf_extraction`, `conf_consistency`, `conf_completeness`, `conf_reliability` | The four factors, weighted 35/25/25/15 |
| Caps | 79 if a record fails its own arithmetic or lacks a key value; 50 if a key value can't be read. So `confidence` is not always the weighted sum of the factors. |
| `confidence_reasons` | Why the record lost points, in plain words |

Across the 155 unique records (138 trips and 17 transactions): High 133, Medium 18, Low 4. Method and validation: [confidence_scoring.md](confidence_scoring.md).

## Using it for ML

- **Unit:** one trip in `gold_trips`. The duplicate page is already removed.
- **Model inputs:** `distance_km`, `bc_share`, `km_vs_est`, `split_gap_share`, `fuel_litres`, `fuel_per_km_since_fill`, `km_that_day`, `route_z_distance`, `route_z_bc_share`. Gaps are set to 0 (`km_vs_est` to 1). Scores are scaled within each run, so compare them only within a run. With more data, split train and test by time and by log, not at random.
- **Coverage:** the province split is empty for every Log 1 trip, and `km_bc` is empty for 37 of the 117 Log 2 trips (no BC driving). Treat empty km by province as 0 only for Log 2.
- **Types to fix before modelling:** `trip_date` is text (ISO format); `page`, `row`, `ml_votes` and `cluster` are stored as decimals (`cluster` is an integer in `gold_trip_clusters`); `year` is text because it can be `unknown`. 12 columns of `gold_trips` are always empty (`vehicle_id`, the provinces other than AB and BC, `duplicate_of`); they are kept so every run has the same schema. `anomaly_score` repeats `if_score`.
- **Labels:** none. Weak labels can come from business findings in `gold_risk_flags` or from `gold_audit_cases`. Real labels need audit outcomes.
- **Leakage to avoid:**
  - Drop all model outputs before training another model: `if_score`, `if_outlier`, `lof_score`, `lof_outlier`, `kmeans_outlier`, `cluster`, `cluster_label`, `cluster_distance`, `anomaly_score`, `ml_votes`, `anomaly_outlier`.
  - When flags are the label, also drop the columns the rules were computed from, such as `split_flagged`, `bc_km_diff` and `tax_impact_cad`.
- **Weighting:** use `confidence` to weight or filter rows. A Low record's values may not match its document.
