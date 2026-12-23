#!/bin/sh
# Runs inside TogoMCP's unprivileged user, mount, PID and network namespaces (started by serve_isolated.sh).
#
# Filesystem: only what TogoMCP needs is bound under /mnt (read-only, except the trial's own directory);
# then /home, /srv, /tmp, /var/tmp, /run/user and /dev/shm are covered with empty tmpfs mounts, so
# credentials, SSH keys, the Tailscale and Docker control sockets, other projects and Windows drives are
# not visible. Network: loopback only, reaching the gateway through the relay. Processes: own PID
# namespace. Environment: rebuilt from nothing.
#
# Required environment: SRC_VENV SRC_UPSTREAM SRC_DATA SRC_MIE SRC_TOOLS SRC_TRIAL PORT
# With arguments, runs them in the same sandbox instead of TogoMCP (used by the offline tests).
set -eu
stage=/mnt
mount -t tmpfs -o mode=755 tmpfs "$stage"   # Also hides /mnt/c, /mnt/d and /mnt/wsl.
bind() {
    mkdir "$stage/$2"
    mount --bind "$1" "$stage/$2"
    [ "${3:-ro}" = rw ] && return 0
    mount -o remount,bind,ro "$stage/$2" 2>/dev/null || mount -o remount,bind,ro,nosuid,nodev "$stage/$2"
}
bind "$SRC_VENV" venv
bind "$SRC_UPSTREAM" upstream
bind "$SRC_DATA" data
bind "$SRC_MIE" mie
bind "$SRC_TOOLS" tools
bind "$SRC_TRIAL" trial rw
for hidden in /home /srv /tmp /var/tmp /run/user /dev/shm; do
    [ -d "$hidden" ] && mount -t tmpfs -o mode=755 tmpfs "$hidden"   # Fails closed: set -e stops the launch.
done
ip link set lo up
port=$PORT
env -i PATH=/usr/bin:/bin python3 -I "$stage/tools/relay.py" "$port" "$stage/trial/gateway.sock" >/dev/null 2>>"$stage/trial/togomcp.err" &
cd "$stage/trial"
set -- ${1+"$@"}
if [ "$#" -gt 0 ]; then
    exec env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$stage/trial/home" "$@"
fi
exec env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$stage/trial/home" \
    PYTHONPATH="$stage/upstream" PYTHONDONTWRITEBYTECODE=1 \
    TOGOMCP_DIR="$stage/data" TOGOMCP_MIE_DIR="$stage/mie" \
    TOGOMCP_QUERY_LOG="$stage/trial/togomcp-calls.jsonl" TOGOMCP_LOG_QUERY_TEXT=1 \
    "$stage/venv/bin/python" -c "from togo_mcp.main import run_local; run_local()" 2>>"$stage/trial/togomcp.err"
