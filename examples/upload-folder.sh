#!/usr/bin/env bash
# Upload a local folder recursively with a durable journal and JSON output.
# Re-running the same command resumes from the existing job directory.
#
# Usage:
#   GOFILE_TOKEN=... ./examples/upload-folder.sh <LOCAL_DIR> <FOLDER_ID> [JOB_DIR]
#
# Example:
#   ./examples/upload-folder.sh ./dataset 00000000-0000-0000-0000-000000000000 ./upload.job

set -euo pipefail

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "Usage: $0 <LOCAL_DIR> <FOLDER_ID> [JOB_DIR]" >&2
  exit 2
fi

LOCAL_DIR="$1"
FOLDER_ID="$2"
JOB_DIR="${3:-./upload.job}"

if [ -f "$JOB_DIR/journal.json" ] || [ -f "$JOB_DIR/journal.sqlite" ]; then
  exec gft upload "$LOCAL_DIR" \
    --recursive \
    --folder-id "$FOLDER_ID" \
    --job-dir "$JOB_DIR" \
    --journal-backend json \
    --resume \
    --json
fi

exec gft upload "$LOCAL_DIR" \
  --recursive \
  --folder-id "$FOLDER_ID" \
  --job-dir "$JOB_DIR" \
  --journal-backend json \
  --json
