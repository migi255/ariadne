#!/bin/sh
# Launch the pinned native GlyGen MCP server (condition A) as a stdio MCP server in TogoMCP's sandbox.
#
#   serve_native.sh TRIAL BUDGET [INTERVAL]   TRIAL an opaque ID such as t03; BUDGET the session's API call budget;
#                                             INTERVAL the minimum seconds between API calls (rate limit; default 0)
#
# The server (.local-eval/glygen-mcp at ba00111, its documented tools unchanged) runs in sandbox.sh's unprivileged
# user, mount, PID and network namespaces. Its only route out is the loopback relay to api_proxy.py, which tunnels
# to api.glygen.org:443 alone and counts every call. FastMCP's stdio transport replaces its HTTP deployment; the
# tools are the same. Every tool gets the same result-size annotation as TogoMCP's tools in this study.
set -eu
trial=${1:?trial ID}
budget=${2:?API call budget}
interval=${3:-0}
case "$interval" in *[!0-9.]*|"") echo "invalid interval" >&2; exit 2 ;; esac
case "$budget" in *[!0-9]*|"") echo "invalid budget" >&2; exit 2 ;; esac
case "$trial" in *[!A-Za-z0-9_-]*|"") echo "invalid trial ID" >&2; exit 2 ;; esac

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
tools="$root/evaluations/togomcp"
runs="${EVAL_RUNS:?source evaluations/glygen/env.sh first}"
port=$(cat "$runs/relay-port")
trial_dir="$runs/trials/$trial"
mkdir -p "$trial_dir/home" "$runs/empty"
echo native > "$trial_dir/server"

python3 -I "$here/api_proxy.py" --socket "$trial_dir/gateway.sock" --log "$trial_dir/gateway.jsonl" --budget "$budget" --min-interval "$interval" \
    >>"$trial_dir/proxy.err" 2>&1 &
proxy=$!
trap 'kill "$proxy" 2>/dev/null; rm -f "$trial_dir/gateway.sock"' EXIT INT TERM
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    [ -S "$trial_dir/gateway.sock" ] && break
    kill -0 "$proxy" 2>/dev/null || { echo "proxy failed to start; see $trial_dir/proxy.err" >&2; exit 1; }
    sleep 0.25
done
[ -S "$trial_dir/gateway.sock" ] || { echo "proxy socket missing" >&2; exit 1; }

SRC_VENV="$root/.local-eval/venvs/glygen-mcp" SRC_UPSTREAM="$root/.local-eval/glygen-mcp" SRC_DATA="$runs/empty" \
SRC_MIE="$runs/empty" SRC_TOOLS="$tools" SRC_TRIAL="$trial_dir" PORT="$port" \
    unshare --user --map-root-user --mount --net --pid --fork --mount-proc --kill-child "$tools/sandbox.sh" \
    /bin/sh -c "exec env HTTPS_PROXY=http://127.0.0.1:$port PYTHONPATH=/mnt/upstream PYTHONDONTWRITEBYTECODE=1 \
        FASTMCP_SHOW_CLI_BANNER=false FASTMCP_CHECK_FOR_UPDATES=off /mnt/venv/bin/python -c 'from mcpapp import mcp; mcp.run()' 2>>/mnt/trial/native.err" \
    | python3 -I -u "$tools/mcp_filter.py" --all
