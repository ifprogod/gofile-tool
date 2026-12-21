#!/usr/bin/env bash
# Download a list of Gofile URLs or content IDs from a text file (one per
# line; blank lines and '#' comment lines are ignored by gft batch itself).
# Individual link failures are collected in the final JSON document instead
# of aborting the run.
#
# For a byte-budgeted verify-only pass (payloads are NOT retained), use:
#   gft check ./links.txt -x --budget 2G --json
#
# Usage:
#   ./examples/download-links.sh <LINKS_FILE> [OUTPUT_DIR] [WORKERS]
#
# Example:
#   ./examples/download-links.sh ./links.txt ./downloads 8

set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 3 ]; then
  echo "Usage: $0 <LINKS_FILE> [OUTPUT_DIR] [WORKERS]" >&2
  exit 2
fi

LINKS_FILE="$1"
OUTPUT_DIR="${2:-./downloads}"
WORKERS="${3:-8}"

if [ ! -f "$LINKS_FILE" ]; then
  echo "Error: links file not found: $LINKS_FILE" >&2
  exit 2
fi

exec gft batch "$LINKS_FILE" \
  -o "$OUTPUT_DIR" \
  --workers "$WORKERS" \
  --json
