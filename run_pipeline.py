import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from ifta_audit.config import load_settings
from ifta_audit.extract.spreadsheet import run_spreadsheets
from ifta_audit.extract.textract import MissingExtraction, make_client, run_textract
from ifta_audit.ingest import ingest, load_manifest
from ifta_audit.silver.build import build_silver
from ifta_audit.gold.build import build_gold
from ifta_audit.storage import aws_session, get_store

STEPS = ["ingest", "extract", "silver", "gold"]


def main() -> None:
    parser = argparse.ArgumentParser(description="IFTA evidence pipeline")
    parser.add_argument("--mode", choices=["local", "aws"], default=None)
    parser.add_argument("--steps", default=",".join(STEPS), help=f"comma-separated subset of {STEPS}")
    parser.add_argument("--live-textract", action="store_true",
                        help="call Textract for documents without saved output (always on in aws mode)")
    parser.add_argument("--force", action="store_true", help="call Textract again even if output exists")
    args = parser.parse_args()

    settings = load_settings(args.mode)
    store = get_store(settings)
    steps = [s.strip() for s in args.steps.split(",")]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"run {run_id}  mode={settings.mode}  steps={steps}")

    if "ingest" in steps:
        docs = ingest(store, run_id)
        dupes = [d.doc_id for d in docs if d.duplicate_of]
        print(f"ingest: {len(docs)} documents registered, exact duplicates: {dupes or 'none'}")
    else:
        docs = load_manifest(store)

    if "extract" in steps:
        print(f"spreadsheets: {run_spreadsheets(store, docs)}")
        live = args.live_textract or settings.mode == "aws"
        client = make_client(aws_session(settings)) if live else None
        try:
            summary = run_textract(store, docs, client, live=live, force=args.force, region=settings.region)
        except MissingExtraction as exc:
            sys.exit(f"textract: {exc}")
        print("textract: " + ", ".join(f"{k}={len(v)}" for k, v in summary.items()))


    if "silver" in steps:
        counts = build_silver(store, run_id)
        print("silver: " + ", ".join(f"{k}={v}" for k, v in counts.items()))

    if "gold" in steps:
        counts = build_gold(store, run_id)
        print("gold: " + ", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
