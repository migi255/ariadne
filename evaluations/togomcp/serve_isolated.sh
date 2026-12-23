#!/bin/sh
# Launch the pinned TogoMCP as a stdio MCP server with no network of its own (evaluation tooling).
#
#   serve_isolated.sh CONDITION TRIAL [BUDGET]   CONDITION is A-G; TRIAL an opaque ID such as t07;
#                                                BUDGET an operator-set query budget (authoring sessions)
#
# The trusted gateway runs outside the namespace and alone holds the route to the configured upstream.
# TogoMCP runs inside unprivileged user, mount, PID and network namespaces (sandbox.sh): it sees only its
# own files, has a clean environment, and reaches only the loopback relay to the gateway's Unix socket.
# Nothing is written to stdout except TogoMCP's MCP protocol stream.
set -eu
condition=${1:?condition A, B, C or D}
trial=${2:?trial ID}
budget=${3:-}
case "$budget" in *[!0-9]*) echo "invalid budget" >&2; exit 2 ;; esac
case "$condition" in A|B|C|D|E|F|G) ;; *) echo "unknown condition" >&2; exit 2 ;; esac
case "$trial" in *[!A-Za-z0-9_-]*|"") echo "invalid trial ID" >&2; exit 2 ;; esac

tools=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$tools/../.." && pwd)
runs="${EVAL_RUNS:-$root/.local-eval/togomcp-runs}"
upstream="$root/.local-eval/togomcp"
port=$(cat "$runs/relay-port")
filter=""   # A study may annotate every tool (GlyGen: all conditions alike); GlyCosmos keeps get_MIE_file only.
grep -q '"annotate_all": true' "$runs/study.json" 2>/dev/null && filter="--all"

python3 -I "$tools/workspace.py" verify "$condition" >&2   # Refuses a variant that is not frozen as recorded.
trial_dir="$runs/trials/$trial"
mkdir -p "$trial_dir/home"
echo "$condition" > "$trial_dir/condition"

"$root/.venv/bin/python" "$tools/gateway.py" --config "$runs/gateway.json" --socket "$trial_dir/gateway.sock" \
    --log "$trial_dir/gateway.jsonl" ${budget:+--max-queries "$budget"} >>"$trial_dir/gateway.err" 2>&1 &
gateway=$!
trap 'kill "$gateway" 2>/dev/null; rm -f "$trial_dir/gateway.sock"' EXIT INT TERM
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    [ -S "$trial_dir/gateway.sock" ] && break
    kill -0 "$gateway" 2>/dev/null || { echo "gateway failed to start; see $trial_dir/gateway.err" >&2; exit 1; }
    sleep 0.25
done
[ -S "$trial_dir/gateway.sock" ] || { echo "gateway socket missing" >&2; exit 1; }

SRC_VENV="$root/.local-eval/venvs/togomcp" SRC_UPSTREAM="$upstream" SRC_DATA="$runs/data" SRC_MIE="$runs/mie/$condition" \
SRC_TOOLS="$tools" SRC_TRIAL="$trial_dir" PORT="$port" \
    unshare --user --map-root-user --mount --net --pid --fork --mount-proc --kill-child "$tools/sandbox.sh" \
    | python3 -I -u "$tools/mcp_filter.py" $filter   # Adds get_MIE_file's result-size annotation (MIE delivered inline).
