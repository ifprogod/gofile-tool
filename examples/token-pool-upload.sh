#!/usr/bin/env bash
set -u

usage() {
  cat <<'EOF'
Usage:
  export GOFILE_TOKEN_A="first-token"
  export GOFILE_TOKEN_B="second-token"
  TOKEN_ENVS="GOFILE_TOKEN_A GOFILE_TOKEN_B" \
    bash examples/token-pool-upload.sh path/to/file.txt

The upload is tried with each named token in order. It moves to the
next token only after an auth error or a rate limit, and stops at the
first success. Token values are never printed.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

if [[ $# -ne 1 ]]; then
  usage >&2
  exit 2
fi

file=$1
token_envs=${TOKEN_ENVS:-}

if [[ -z "$token_envs" ]]; then
  printf '%s\n' 'Set TOKEN_ENVS to the names of your token variables.' >&2
  usage >&2
  exit 2
fi

if [[ ! -f "$file" ]]; then
  printf 'No such file: %s\n' "$file" >&2
  exit 2
fi

if ! command -v gofile-tool >/dev/null 2>&1; then
  printf '%s\n' 'gofile-tool is not on your PATH.' >&2
  exit 2
fi

read -r -a token_names <<<"$token_envs"
last_output=""
last_status=2
tried=0

for name in "${token_names[@]}"; do
  if [[ ! "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
    printf 'Not a valid environment variable name: %s\n' "$name" >&2
    exit 2
  fi

  token=${!name:-}
  if [[ -z "$token" ]]; then
    printf 'Skipping %s because it is empty.\n' "$name" >&2
    continue
  fi

  tried=$((tried + 1))
  output=$(GOFILE_TOKEN="$token" gofile-tool upload "$file" --json)
  status=$?

  if [[ $status -eq 0 ]]; then
    printf '%s\n' "$output"
    exit 0
  fi

  last_output=$output
  last_status=$status

  if [[ $status -eq 3 ]]; then
    printf 'The token in %s was not accepted, trying the next one.\n' "$name" >&2
    continue
  fi

  if [[ $status -eq 4 ]]; then
    case "$output" in
      *'"code": "RATE_LIMIT"'* | *'"code":"RATE_LIMIT"'*)
        printf 'The token in %s is rate limited, trying the next one.\n' "$name" >&2
        continue
        ;;
    esac
  fi

  printf '%s\n' "$output"
  exit "$status"
done

if [[ $tried -eq 0 ]]; then
  printf '%s\n' 'None of the named token variables had a value.' >&2
  exit 2
fi

printf '%s\n' 'Every token in the pool failed.' >&2
printf '%s\n' "$last_output"
exit "$last_status"
