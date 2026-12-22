#!/usr/bin/env bash
# Run a bounded Gofile transfer using a private multi-token pool for 429
# rotation, cooperative request pacing (--max-rps), and AIMD congestion
# control (--adaptive-rate).
#
# Token pool file format:
#   - One Gofile API token per line; chmod 0600 is REQUIRED (the CLI refuses
#     a pool file whose group/other permission bits are set).
#   - Blank lines and '#' comment lines are ignored.
#
# Exit codes (from the automation contract):
#   0   Success (ok: true)
#   2   Invalid input / unsafe path / collision
#   3   Auth / access / not found / expired / frozen
#   4   Network / rate limit / deadline / busy
#   5   Partial failure / integrity error
#   6   Other runtime or budget error
#   130 Cancelled (SIGINT/SIGTERM)
#
# Usage:
#   ./examples/rotate-tokens.sh download <CONTENT_ID> <OUTPUT_DIR> <POOL_FILE> [MAX_RPS]
#   ./examples/rotate-tokens.sh upload   <LOCAL_PATH> <FOLDER_ID>  <POOL_FILE> [MAX_RPS]
#
# Examples:
#   chmod 0600 ./tokens.txt
#   ./examples/rotate-tokens.sh download AbCdEf12 ./downloads ./tokens.txt 4
#   ./examples/rotate-tokens.sh upload ./dataset 00000000-0000-0000-0000-000000000000 ./tokens.txt 4

set -euo pipefail

if [ "$#" -lt 4 ] || [ "$#" -gt 5 ]; then
  echo "Usage: $0 <download|upload> <TARGET> <DEST_OR_FOLDER_ID> <POOL_FILE> [MAX_RPS]" >&2
  exit 2
fi

MODE="$1"
TARGET="$2"
DEST="$3"
POOL_FILE="$4"
MAX_RPS="${5:-4}"

if [ ! -f "$POOL_FILE" ]; then
  echo "Error: token pool file not found: $POOL_FILE" >&2
  exit 2
fi

# Loadable tokens for the stderr summary (blank and comment lines skipped).
POOL_TOKENS="$(grep -cve '^[[:space:]]*#' -e '^[[:space:]]*$' "$POOL_FILE" || true)"

# Capture the JSON envelope on BOTH outcomes: the assignment is guarded so
# `set -e` cannot swallow a non-zero transfer before the envelope is printed.
if [ "$MODE" = download ]; then
  if OUTPUT="$(gft download "$TARGET" \
      -o "$DEST" \
      --token-pool "$POOL_FILE" \
      --max-rps "$MAX_RPS" \
      --adaptive-rate \
      --json)"; then
    STATUS=0
  else
    STATUS=$?
  fi
elif [ "$MODE" = upload ]; then
  if OUTPUT="$(gft upload "$TARGET" \
      --recursive \
      --folder-id "$DEST" \
      --token-pool "$POOL_FILE" \
      --max-rps "$MAX_RPS" \
      --adaptive-rate \
      --json)"; then
    STATUS=0
  else
    STATUS=$?
  fi
else
  echo "Error: mode must be 'download' or 'upload', got: $MODE" >&2
  exit 2
fi

printf '%s\n' "$OUTPUT"

# Concise summary on stderr: envelope status, error code, warnings, pool size.
python3 - "$OUTPUT" "$POOL_TOKENS" <<'PY' || true
import json
import sys

raw, pool_tokens = sys.argv[1], sys.argv[2]
try:
    env = json.loads(raw)
except Exception:
    print("summary: response was not JSON", file=sys.stderr)
    sys.exit(0)
error = env.get("error") or {}
warnings = env.get("warnings") or []
parts = [f"ok={env.get('ok')}", f"pool_tokens={pool_tokens}"]
if error.get("code"):
    parts.append(f"error={error['code']}")
if warnings:
    parts.append(f"warnings={len(warnings)}")
print("summary: " + " ".join(parts), file=sys.stderr)
for item in warnings:
    print(f"warning: {item}", file=sys.stderr)
PY

exit "$STATUS"
