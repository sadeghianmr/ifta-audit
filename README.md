# ifta-audit

Extraction, normalization and risk analytics for IFTA audit evidence: fuel receipts, typed trip logs and scanned trip sheets. Built as a case study for the Government of Alberta (Data Scientist, IFTA evidence analytics).

Work in progress.

## Layout

| Path | Contents |
|---|---|
| `src/ifta_audit/` | Pipeline code |
| `run_pipeline.py` | Entry point |
| `data/raw/` | Evidence files as received |
| `data/bronze/` | Extraction output (Textract JSON, parsed spreadsheet) |
| `data/silver/`, `data/gold/` | Generated tables (not committed) |
| `reference/` | Tax rates, road distances, place names, benchmarks |
| `sql/` | Athena / DuckDB queries |
| `template.yaml`, `statemachine/` | AWS resources (SAM) |
| `docs/` | Design and findings |

## Modes

The same code runs in two modes:

- `aws`: reads and writes the S3 bucket, calls Textract, queries through Athena.
- `local`: reads and writes `data/`, reuses the saved Textract output in `data/bronze/`, queries through DuckDB. No AWS account needed.

```bash
pip install -r requirements.txt
python run_pipeline.py --mode local
```
