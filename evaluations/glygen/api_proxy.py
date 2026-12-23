"""Allowlisted, counting HTTPS CONNECT proxy for the native GlyGen MCP server (evaluation tooling, stdlib only).

The native server (condition A) runs in the same sandbox as TogoMCP, with no network except a loopback relay to
this proxy's Unix socket. The proxy opens a tunnel only to ALLOW (api.glygen.org:443), one per API call (the server
makes each call with a fresh requests.post), within a per-session budget. It sees only the tunnel, never the TLS
content. Every tunnel is logged in the gateway log's schema, so report.py counts API calls as it counts queries.

    api_proxy.py --socket PATH --log PATH.jsonl --budget N [--allow HOST:PORT] [--min-interval SECONDS]

--min-interval spaces the opening of tunnels (rate limiting); a waiting call is delayed, never refused.
"""

import argparse
import json
import os
import socket
import socketserver
import threading
import time

IDLE = 90  # Seconds a tunnel may stay silent before it is closed.


class Proxy:
    def __init__(self, log, budget, allow, interval=0.0):
        self.log_path, self.budget, self.allow, self.lock = log, budget, allow, threading.Lock()
        self.used, self.interval, self.last = 0, interval, 0.0
        if os.path.exists(log):  # A restarted proxy keeps the session's count.
            with open(log, encoding="utf-8") as handle:
                self.used = sum(1 for line in handle if json.loads(line).get("counted"))

    def log(self, record):
        record["time"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with self.lock, open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

    def admit(self, target):
        """(record, None) when the tunnel may open and is counted, else (record, refusal reason)."""
        with self.lock:
            record = {"n": self.used + 1, "target": target}
            if target != self.allow:
                return record, f"only CONNECT {self.allow} is allowed"
            if self.used >= self.budget:
                return record, f"API call budget of {self.budget} for this session is used up"
            wait = self.last + self.interval - time.monotonic()
            if wait > 0:  # Held under the lock, so concurrent calls queue in order.
                time.sleep(wait)
            self.last = time.monotonic()
            self.used += 1
            return record, None


def pipe(source, sink, counter, key):
    try:
        while data := source.recv(65536):
            sink.sendall(data)
            counter[key] += len(data)
    except OSError:
        pass
    finally:
        for s in (source, sink):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def make_handler(proxy):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            client = self.request
            client.settimeout(IDLE)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 8192:
                chunk = client.recv(1024)
                if not chunk:
                    return
                head += chunk
            line = head.split(b"\r\n", 1)[0].decode("latin-1").split()
            if len(line) != 3 or line[0] != "CONNECT":
                proxy.log({"decision": "refused", "reason": "only CONNECT is served"})
                return client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
            record, reason = proxy.admit(line[1])
            if reason:
                record.update(decision="refused", reason=reason)
                proxy.log(record)
                body = reason.encode()
                return client.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
            host, port = line[1].rsplit(":", 1)
            started, counter = time.monotonic(), {"up": 0, "down": 0}
            record.update(decision="forwarded", counted=True)
            try:
                upstream = socket.create_connection((host, int(port)), timeout=30)
            except OSError as error:
                record.update(outcome="unreachable", reason=type(error).__name__, elapsed_ms=round((time.monotonic() - started) * 1000))
                proxy.log(record)
                return client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            upstream.settimeout(IDLE)
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            rest = head.split(b"\r\n\r\n", 1)[1]
            if rest:
                upstream.sendall(rest)
                counter["up"] += len(rest)
            back = threading.Thread(target=pipe, args=(upstream, client, counter, "down"), daemon=True)
            back.start()
            pipe(client, upstream, counter, "up")
            back.join(IDLE)
            upstream.close()
            record.update(outcome="ok", elapsed_ms=round((time.monotonic() - started) * 1000),
                          bytes=counter["down"], bytes_up=counter["up"])
            proxy.log(record)
    return Handler


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(socket_path, log, budget, allow="api.glygen.org:443", interval=0.0):
    if type(budget) is not int or budget < 1:
        raise ValueError("budget must be a positive integer")
    if os.path.exists(socket_path):
        os.unlink(socket_path)
    server = UnixServer(socket_path, make_handler(Proxy(log, budget, allow, interval)))
    os.chmod(socket_path, 0o600)
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--socket", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--budget", type=int, required=True)
    parser.add_argument("--allow", default="api.glygen.org:443")
    parser.add_argument("--min-interval", type=float, default=0.0)
    args = parser.parse_args()
    server = serve(args.socket, args.log, args.budget, args.allow, args.min_interval)
    parent = os.getppid()

    def watch():  # Stop when the launcher is gone: its EXIT trap may not run when Claude Code ends the server.
        while os.getppid() == parent:
            time.sleep(1)
        server.shutdown()
    threading.Thread(target=watch, daemon=True).start()
    server.serve_forever()
