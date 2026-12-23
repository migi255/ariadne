"""Read-only SPARQL gateway for the TogoMCP proof of concept (evaluation tooling, not Ariadne's core).

It is the only process that can reach the one configured upstream endpoint. TogoMCP runs in a network
namespace without network access and reaches this gateway only through a Unix socket relay. Every
request is checked before it is forwarded:

- only standard SPARQL 1.1 SELECT or ASK that rdflib parses (no Update, DESCRIBE, CONSTRUCT or vendor pragmas);
- no SERVICE, anywhere, and no client-supplied protocol dataset parameters;
- every FROM, FROM NAMED, GRAPH IRI and GRAPH-variable VALUES member must be on the allowlist, including
  inside OPTIONAL, UNION, MINUS, EXISTS and subqueries;
- "strict" mode (the default until the endpoint's dataset handling is qualified): only GRAPH <allowlisted IRI>
  is admitted, or GRAPH ?g where ?g is pinned (see pinned_graph_variables); FROM, FROM NAMED, patterns without
  a graph and other GRAPH variables are refused, so nothing depends on how the endpoint treats dataset clauses
  or parameters. "dataset" mode instead sends the
  allowlist as the protocol dataset and must not be used before that qualification;
- "from" mode (only after a preflight shows the endpoint honours FROM): FROM and FROM NAMED naming allowlisted
  graphs are admitted, so standard FROM-pinned queries run unchanged; unpinned patterns need a FROM and
  GRAPH variables a FROM NAMED, all on the allowlist; still no dataset parameters are sent;
- Virtuoso's read-only free-text predicate bif:contains is admitted; any other bif: or sql: call is refused;
- a result the endpoint truncated at its own row cap is withheld, like an oversized or partial one;
- a per-session query budget, a response size cap, a server-side timeout hint and a client-side timeout.

    gateway.py --config CONFIG.json --socket PATH --log PATH.jsonl
"""

import argparse
import re
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import socket
import socketserver
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import ProxyHandler, Request, build_opener

from rdflib import URIRef, Variable
from rdflib.plugins.sparql.parser import parseUpdate

from ariadne.http_source import validate_proxy, validate_url
from ariadne.provider import _NoRedirect
from ariadne.lint import _parse

ACCEPTED = ("text/csv", "application/sparql-results+json", "application/sparql-results+xml", "text/tab-separated-values")
TIMEOUT_MARKERS = ("S1T00", "SR171", "timed out", "Timeout", "timeout")


def load_config(path):
    with open(path, encoding="utf-8") as handle:
        config = json.load(handle)
    if not config.get("upstream"):
        raise ValueError("No upstream configured; the gateway does not start without one")
    validate_url(config["upstream"])
    if config.get("proxy"):
        validate_proxy(config["proxy"])
    allow = config.get("allow_graphs")
    if not allow or any(not isinstance(g, str) or not g for g in allow):
        raise ValueError("An explicit, non-empty graph allowlist is required")
    if config.get("scope_mode") not in ("dataset", "strict", "from"):
        raise ValueError("scope_mode must be 'strict', 'from' or 'dataset'")
    if config.get("transport", "sparql-protocol") not in TRANSPORTS:
        raise ValueError("transport must be one of " + ", ".join(sorted(TRANSPORTS)))
    if config["scope_mode"] == "dataset" and not TRANSPORTS[config.get("transport", "sparql-protocol")]().dataset_parameters:
        raise ValueError("this transport cannot send dataset parameters; use 'strict' or 'from' scope")
    for key in ("max_queries", "max_response_bytes", "server_timeout_seconds", "client_grace_seconds"):
        if type(config.get(key)) is not int or config[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    return config


VENDOR = re.compile(r"\b(bif|sql):([A-Za-z_][\w-]*)")


def check(query, config):
    """(dataset protocol parameters to send, None) if admissible, else (None, reason)."""
    stripped = re.sub(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|<[^<>"\s]*>|#[^\n]*', " ", query)
    vendor = {(prefix, name) for prefix, name in VENDOR.findall(stripped)}
    if vendor - {("bif", "contains")}:
        return None, "only the bif:contains free-text predicate is admitted among vendor functions"
    if vendor and not re.search(r"(?im)^\s*PREFIX\s+bif:", query):
        query = "PREFIX bif: <bif:>\n" + query  # Parsed with the prefix declared; the original text is forwarded.
    try:
        parsed, clauses = _parse(query)
    except Exception:  # pyparsing and algebra errors share no base class.
        try:
            parseUpdate(query)
            return None, "SPARQL Update is not admitted"
        except Exception:
            return None, "not a standard SPARQL 1.1 query (vendor pragmas such as DEFINE are not admitted)"
    form = query_form(query)
    if form not in ("SelectQuery", "AskQuery"):
        return None, "only SELECT and ASK are admitted"
    if parsed["service"]:
        return None, "SERVICE is not admitted"
    allow, mode = set(config["allow_graphs"]), config["scope_mode"]
    strict = mode == "strict"
    pinned = pinned_graph_variables(query, allow) if strict else set()
    default = [str(c["default"]) for c in clauses if "default" in c]  # CompValue.get returns the key when absent.
    named = [str(c["named"]) for c in clauses if "named" in c]
    if any(g not in allow for g in default + named):
        return None, "a FROM or FROM NAMED graph is not on the allowlist"
    graph_vars = False
    for graph in parsed["graphs"]:
        if isinstance(graph, URIRef):
            if str(graph) not in allow:
                return None, f"GRAPH <{graph}> is not on the allowlist"
            continue
        if graph in pinned:
            continue
        graph_vars = True
        if any(not isinstance(v, URIRef) or str(v) not in allow for v in parsed["values"].get(graph, ())):
            return None, f"VALUES for GRAPH ?{graph} include a graph that is not on the allowlist"
    unscoped = any(t["graph"] is None for t in parsed["triples"])
    if strict and (graph_vars or unscoped or default or named):
        return None, "strict scope: put every pattern inside GRAPH <allowed graph IRI>; FROM, FROM NAMED, unpinned patterns and GRAPH variables are not admitted"
    if mode == "from" and (unscoped and not default or graph_vars and not named):
        return None, "unpinned patterns need FROM <allowed graph>, and GRAPH variables need FROM NAMED <allowed graph>"
    if default or named:
        if graph_vars and not named:
            return None, "a GRAPH variable with FROM but no FROM NAMED has an undefined graph set"
        return {}, None  # The query's own dataset clauses, all on the allowlist, define the dataset.
    if unscoped or graph_vars:
        ordered = sorted(allow)
        return {"default-graph-uri": ordered, "named-graph-uri": ordered}, None
    return {}, None


def pinned_graph_variables(query, allow):
    """Variables that cannot name a graph outside ``allow`` anywhere in the query (approved 2026-10-16).

    A variable is pinned when a VALUES block at the top level of the WHERE group binds it in every row to an
    allowlisted IRI (no UNDEF), and it occurs in no subquery, whose variables are scoped separately. The group's
    elements are joined, so every solution, and every GRAPH ?g in OPTIONAL, UNION, MINUS or EXISTS evaluated
    for it, has ?g among those IRIs. A block anywhere else, or after WHERE, pins nothing.
    """
    from rdflib.plugins.sparql.parser import parseQuery
    from rdflib.plugins.sparql.parserutils import CompValue

    where, pinned, scoped = parseQuery(query)[1].get("where"), set(), set()
    if not isinstance(where, CompValue) or where.name != "GroupGraphPatternSub":
        return pinned
    for part in where.get("part") or ():
        if isinstance(part, CompValue) and part.name == "InlineData":  # An empty group ("ASK {}") holds a plain string.
            names = list(part["var"])
            rows = [[value] for value in part.get("value") or ()] if len(names) == 1 else [list(row) for row in part.get("value") or ()]
            for i, name in enumerate(names):
                if all(len(row) == len(names) and isinstance(row[i], URIRef) and str(row[i]) in allow for row in rows):
                    pinned.add(name)

    def collect(node, inside):
        if isinstance(node, CompValue):
            inside = inside or node.name == "SubSelect"
            for value in node.values():
                collect(value, inside)
        elif isinstance(node, Variable):
            if inside:
                scoped.add(node)
        elif isinstance(node, (list, tuple)) or type(node).__name__ == "ParseResults":
            for item in node:
                collect(item, inside)
    collect(where, False)
    return pinned - scoped


def query_form(query):
    from rdflib.plugins.sparql.algebra import translateQuery
    from rdflib.plugins.sparql.parser import parseQuery
    return translateQuery(parseQuery(query)).algebra.name


class UpstreamFailure(Exception):
    """An upstream answer that is withheld: (HTTP status for the client, logged outcome, message)."""
    def __init__(self, status, outcome, message):
        super().__init__(message)
        self.status, self.outcome, self.message = status, outcome, message


class ProtocolTransport:
    """The default upstream leg: one standard SPARQL 1.1 protocol POST to the configured endpoint."""
    dataset_parameters = True  # Can carry default-graph-uri / named-graph-uri, so "dataset" mode is possible.
    query_forms = ("SelectQuery", "AskQuery")

    def __init__(self, config, opener):
        self.config, self.opener = config, opener

    def refusal(self, query):
        """A reason to refuse a query this transport cannot carry faithfully, checked before it is counted."""
        return None

    def send(self, query, dataset, accept):
        """(content type, body) of a complete answer, or UpstreamFailure; nothing partial is returned."""
        config, limit = self.config, self.config["max_response_bytes"]
        form = [("query", query), ("timeout", str(config["server_timeout_seconds"] * 1000))]
        form += [(key, value) for key, values in dataset.items() for value in values]
        request = Request(config["upstream"], data=urlencode(form).encode("utf-8"), method="POST",
                          headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": accept,
                                   "Accept-Encoding": "identity", "User-Agent": "ariadne-eval-gateway/0.1"})
        try:
            with self.opener.open(request, timeout=config["server_timeout_seconds"] + config["client_grace_seconds"]) as response:
                body = response.read(limit + 1)
                kind = response.headers.get("Content-Type", accept)
                if response.headers.get("X-SPARQL-MaxRows"):  # Virtuoso's silent row cap.
                    raise UpstreamFailure(413, "server_truncated", "the endpoint truncated the result at "
                                          f"{response.headers['X-SPARQL-MaxRows']} rows; narrow the query, aggregate or add LIMIT")
                if response.headers.get("X-SQL-State"):  # Virtuoso "anytime" partial result.
                    raise UpstreamFailure(504, "server_partial", "the endpoint stopped the query at its "
                                          "time limit and returned a partial result; it is withheld")
                if len(body) > limit:
                    raise UpstreamFailure(413, "too_large", f"result exceeds {limit} bytes; narrow the query or add LIMIT")
        except HTTPError as error:
            text = error.read(4096).decode("utf-8", "replace")
            if any(marker in text for marker in TIMEOUT_MARKERS):
                raise UpstreamFailure(504, "server_timeout", "the endpoint cancelled the query at its time limit") from None
            raise UpstreamFailure(502, "upstream_error", f"endpoint error {error.code}: {text[:500]}") from None
        except (TimeoutError, socket.timeout):
            raise UpstreamFailure(504, "client_timeout", "no answer within the gateway's time limit; "
                                  "the endpoint may still be running the query") from None
        except (URLError, OSError) as error:
            reason = getattr(error, "reason", error)
            outcome = "client_timeout" if isinstance(reason, (TimeoutError, socket.timeout)) else "unreachable"
            raise UpstreamFailure(504 if outcome == "client_timeout" else 502, outcome,
                                  "endpoint unreachable" if outcome == "unreachable"
                                  else "no answer within the gateway's time limit") from None
        return kind, body


def _glygen_cgi():
    spec = importlib.util.spec_from_file_location("glygen_cgi", Path(__file__).parents[1] / "glygen" / "glygen_cgi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.UpstreamFailure = UpstreamFailure
    return module.GlyGenCGITransport


# Transports are chosen by name from this fixed table, never by a module path from the configuration.
TRANSPORTS = {"sparql-protocol": lambda: ProtocolTransport, "glygen-cgi": _glygen_cgi}


class Gateway:
    def __init__(self, config, log_path):
        self.config, self.log_path = config, log_path
        self.used, self.lock = 0, threading.Lock()
        if os.path.exists(log_path):  # A restarted server keeps the session's budget.
            with open(log_path, encoding="utf-8") as handle:
                self.used = sum(1 for line in handle if json.loads(line).get("counted"))
        handler = ProxyHandler({"http": config["proxy"], "https": config["proxy"]} if config.get("proxy") else {})
        opener = build_opener(handler, _NoRedirect())  # Never environment proxies; never redirects.
        self.transport = TRANSPORTS[config.get("transport", "sparql-protocol")]()(config, opener)

    def log(self, record):
        record["time"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def handle(self, params, accept):
        """(status, content type, body bytes) for one client request."""
        probe = params.get("query", [""])[0].strip() == "ASK {}" and set(params) == {"query"}
        if probe:  # TogoMCP's liveness probe must never queue behind a slow query, or the endpoint looks dead.
            return self._handle(params, accept)
        with self.lock:  # One counted upstream query at a time.
            return self._handle(params, accept)

    def _handle(self, params, accept):
        started = time.monotonic()
        queries = params.get("query", [])
        record = {"n": self.used + 1, "query": queries[0] if len(queries) == 1 else None}
        if set(params) != {"query"} or len(queries) != 1:
            return self.refuse(record, 400, "only one `query` parameter is accepted; dataset parameters are set by the gateway")
        query = queries[0]
        record["query_sha256"] = hashlib.sha256(query.encode("utf-8")).hexdigest()
        probe = query.strip() == "ASK {}"
        if not probe and self.used >= self.config["max_queries"]:
            return self.refuse(record, 429, f"query budget of {self.config['max_queries']} for this session is used up")
        dataset, reason = check(query, self.config)
        if not reason and query_form(query) not in self.transport.query_forms:
            reason = "this endpoint answers SELECT only; for a yes/no question use SELECT ... LIMIT 1"
        if not reason:
            reason = self.transport.refusal(query)
        if reason:
            return self.refuse(record, 403, "query refused by the evaluation gateway: " + reason)
        if not probe:
            self.used += 1
        record.update(decision="forwarded", dataset_injected=bool(dataset), counted=not probe)
        try:
            kind, body = self.transport.send(query, dataset, accept)
        except UpstreamFailure as failure:
            return self.fail(record, started, failure.status, failure.outcome, failure.message)
        record.update(outcome="ok", status=200, bytes=len(body), elapsed_ms=round((time.monotonic() - started) * 1000))
        if kind.startswith("text/csv"):
            record["rows"] = max(0, body.count(b"\n") - 1)
        self.log(record)
        return 200, kind, body

    def refuse(self, record, status, message):
        record.update(decision="refused", status=status, reason=message)
        self.log(record)
        return status, "text/plain; charset=utf-8", message.encode("utf-8")

    def fail(self, record, started, status, outcome, message):
        record.update(outcome=outcome, status=status, reason=message, elapsed_ms=round((time.monotonic() - started) * 1000))
        self.log(record)
        return status, "text/plain; charset=utf-8", message.encode("utf-8")


def make_handler(gateway):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path.split("?", 1)[0] != "/sparql" or "?" in self.path:
                return self.reply(404, "text/plain", b"only POST /sparql with a form body is served")
            size = int(self.headers.get("Content-Length", "0") or 0)
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/x-www-form-urlencoded" or size > 1_000_000:
                return self.reply(415, "text/plain", b"a urlencoded form of at most 1 MB is required")
            params = parse_qs(self.rfile.read(size).decode("utf-8", "replace"), keep_blank_values=True)
            accept = self.headers.get("Accept", "text/csv").split(",")[0].split(";")[0].strip()
            try:
                self.reply(*gateway.handle(params, accept if accept in ACCEPTED else "text/csv"))
            except Exception as error:  # Fail closed: never forward after an unexpected error.
                gateway.log({"decision": "refused", "status": 500, "reason": f"gateway error: {type(error).__name__}"})
                self.reply(500, "text/plain", b"query refused by the evaluation gateway: internal error")

        def do_GET(self):
            self.reply(405, "text/plain", b"use POST")

        def reply(self, status, kind, body):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def address_string(self):
            return "relay"

        def log_message(self, *args):
            pass
    return Handler


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(config_path, socket_path, log_path, max_queries=None):
    config = load_config(config_path)
    if max_queries is not None:
        if max_queries < 1:
            raise ValueError("max_queries must be a positive integer")
        config["max_queries"] = max_queries
    gateway = Gateway(config, log_path)
    if os.path.exists(socket_path):
        os.unlink(socket_path)
    server = UnixServer(socket_path, make_handler(gateway))
    os.chmod(socket_path, 0o600)
    return server


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--max-queries", type=int, help="operator override of the session query budget")
    args = parser.parse_args(argv)
    try:
        server = serve(args.config, args.socket, args.log, args.max_queries)
    except (ValueError, OSError) as error:
        print(f"gateway: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    exit_with_launcher(server)
    server.serve_forever()


def exit_with_launcher(server):
    """Stop serving when the launching script is gone. When Claude Code ends an MCP server, the launcher's EXIT
    trap may not run, so a gateway left behind would otherwise keep its socket open indefinitely."""
    parent = os.getppid()

    def watch():
        while os.getppid() == parent:
            time.sleep(1)
        server.shutdown()
    threading.Thread(target=watch, daemon=True).start()


if __name__ == "__main__":
    main(sys.argv[1:])
