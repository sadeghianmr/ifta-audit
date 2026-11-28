#!/usr/bin/env bash
# Upload what the Glue jobs need after `sam deploy`: the ifta_audit package, the job script
# and the reference files, plus the dashboard and the deliverable PDFs the reviewer link opens.
# Run again whenever src/, reference/, docs/dashboard.html or deliverables/ changes.
set -euo pipefail
cd "$(dirname "$0")/.."

BUCKET=$(aws cloudformation describe-stacks --stack-name ifta-audit --region us-east-2 \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)

mkdir -p dist
rm -f dist/ifta_audit.zip
(cd src && zip -qr ../dist/ifta_audit.zip ifta_audit -x '*__pycache__*')

aws s3 cp dist/ifta_audit.zip "s3://$BUCKET/code/ifta_audit.zip"
aws s3 cp aws/glue_job.py "s3://$BUCKET/code/glue_job.py"
aws s3 sync reference "s3://$BUCKET/reference/" --exclude ".gitkeep" --exclude "confidence_review_labels.csv"
aws s3 cp docs/dashboard.html "s3://$BUCKET/dashboard/dashboard.html" --content-type "text/html; charset=utf-8"
aws s3 sync deliverables "s3://$BUCKET/dashboard/docs/" --exclude "*" --include "*.pdf" --content-type application/pdf
echo "code, reference files, dashboard and deliverable PDFs uploaded to s3://$BUCKET"
