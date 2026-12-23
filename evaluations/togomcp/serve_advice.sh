#!/bin/sh
# Launch the Ariadne advice MCP server for one session over the study's frozen package (evaluation tooling).
#   serve_advice.sh TRIAL       reads $EVAL_RUNS/advice/package.json; logs to $EVAL_RUNS/trials/TRIAL/advice.jsonl
set -eu
trial=${1:?trial ID}
case "$trial" in *[!A-Za-z0-9_-]*|"") echo "invalid trial ID" >&2; exit 2 ;; esac
tools=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$tools/../.." && pwd)
runs="${EVAL_RUNS:?source the study's env.sh first}"
mkdir -p "$runs/trials/$trial"
exec "$root/.venv/bin/python" -I -u "$tools/advice_server.py" "$runs/advice/package.json" "$runs/trials/$trial/advice.jsonl" \
    2>>"$runs/trials/$trial/advice.err"
