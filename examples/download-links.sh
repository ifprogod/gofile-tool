#!/usr/bin/env bash
# Download a list of Gofile URLs or content IDs from a text file (one per line).
# Blank lines and lines starting with '#' are ignored.
#
# Usage:
#   ./examples/download-links.sh <LINKS_FILE> [OUTPUT_DIR] [BUDGET] [WORKERS]
#
# Example:
#   ./examples/download-links.sh ./links.txt ./downloads 2G 8

set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 4 ]; then
  echo "Usage: $0 <LINKS_FILE> [OUTPUT_DIR] [BUDGET] [WORKERS]" >&2
  exit 2
fi

LINKS_FILE="$1"
OUTPUT_DIR="${2:-./downloads}"
BUDGET="${3:-2G}"
WORKERS="${4:-8}"

if [ ! -f "$LINKS_FILE" ]; then
  echo "Error: links file not found: $LINKS_FILE" >&2
  exit 2
fi

TARGETS=()
while IFS= read -r line || [ -n "$line" ]; do
  line="${line#"${line%%[![:space:]]*}"}"
  line="${line%"${line##*[![:space:]]}"}"
  if [ -z "$line" ] || [[ "$line" == \#* ]]; then
    continue
  fi
  TARGETS+=("$line")
done < "$LINKS_FILE"

if [ "${#TARGETS[@]}" -eq 0 ]; then
  echo "Error: no URLs or content IDs found in $LINKS_FILE" >&2
  exit 2
fi

exec gft download "${TARGETS[@]}" \
  -o "$OUTPUT_DIR" \
  --budget "$BUDGET" \
  --workers "$WORKERS" \
  --continue-on-error \
  --json
