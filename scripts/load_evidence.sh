#!/usr/bin/env bash
# Upload the evidence files to raw/. Each upload starts the pipeline through EventBridge.
# Files go up one at a time with a pause, so each run finds the previous run's Textract
# output already saved instead of calling Textract again for the same pages.
set -euo pipefail
cd "$(dirname "$0")/.."

BUCKET=$(aws cloudformation describe-stacks --stack-name ifta-audit --region us-east-2 \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
PAUSE=${PAUSE:-180}

files=(data/raw/*)
for i in "${!files[@]}"; do
  aws s3 cp "${files[$i]}" "s3://$BUCKET/raw/$(basename "${files[$i]}")"
  if [ "$i" -lt $(( ${#files[@]} - 1 )) ]; then
    echo "waiting ${PAUSE}s before the next file"
    sleep "$PAUSE"
  fi
done
echo "evidence uploaded; follow the runs in the Step Functions console (ifta-audit-pipeline)"
