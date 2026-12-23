"""Read-only local SPARQL endpoint over one N-Quads file, for controlled experiments (evaluation tooling).

    serve_sparql.py DATA.nq PORT [--timeout SECONDS]

Binds 127.0.0.1 only. Answers SELECT and ASK (GET or form POST, parameter `query`) as CSV, TSV or SPARQL JSON,
following the Accept header. Refuses updates, SERVICE, and every other query form. rdflib never loads a FROM
graph from the network here: FROM and FROM NAMED select graphs of the loaded file only. The SPARQL protocol
parameters default-graph-uri and named-graph-uri define the dataset of a query without dataset clauses (the
default graph is the merge of the listed graphs); a listed graph the file does not hold is refused. Without
either, the default graph is empty and GRAPH <iri> reads the file's named graphs. A query that runs past
the time limit gets a 503 whose text says "timeout" (the evaluation gateway reports it as a server timeout);
rdflib cannot cancel it, so it finishes in the background. Every request is logged to stderr with its time.
"""

import argparse
import concurrent.futures
import http.server
import re
import sys
import time
from urllib.parse import parse_qs

import rdflib.plugins.sparql
from rdflib import Dataset, URIRef
from rdflib.plugins.sparql import prepareQuery

rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS = False  # FROM never fetches a graph IRI.
rdflib.plugins.sparql.SPARQL_DEFAULT_GRAPH_UNION = False  # The default graph is what the request defines.
FORMATS = (("text/csv", "csv"), ("text/tab-separated-values", "tsv"), ("application/sparql-results+json", "json"),
           ("application/json", "json"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data")
    parser.add_argument("port", type=int)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    data = Dataset()
    data.parse(args.data, format="nquads")
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    held = {str(g.identifier) for g in data.graphs() if len(g)}
    views = {}

    def view(defaults, named):
        """The protocol dataset: a merged default graph and the listed named graphs, built once per request shape."""
        key = (tuple(sorted(defaults)), tuple(sorted(named)))
        if key not in views:
            subset = Dataset()
            for iri in defaults:
                for triple in data.graph(URIRef(iri)):
                    subset.default_context.add(triple)
            for iri in named:
                target = subset.graph(URIRef(iri))
                for triple in data.graph(URIRef(iri)):
                    target.add(triple)
            views[key] = subset
        return views[key]
    print(f"loaded {len(data)} quads from {args.data}; serving http://127.0.0.1:{args.port}/sparql", file=sys.stderr)

    class Handler(http.server.BaseHTTPRequestHandler):
        def reply(self, status, kind, body):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def answer(self, params):
            started = time.monotonic()
            queries = params.get("query", [])
            if self.path.split("?")[0] != "/sparql" or len(queries) != 1:
                return self.reply(400, "text/plain", b"one query parameter on /sparql is required")
            text = queries[0]
            if re.search(r"(?i)\bSERVICE\b", text):
                return self.reply(400, "text/plain", b"SERVICE is not supported by this endpoint")
            try:
                prepared = prepareQuery(text)
            except Exception as error:  # A parse error is the client's.
                return self.reply(400, "text/plain", f"query parse error: {error}".encode())
            if prepared.algebra.name not in ("SelectQuery", "AskQuery"):
                return self.reply(400, "text/plain", b"only SELECT and ASK are supported")
            wanted = self.headers.get("Accept", "application/sparql-results+json")
            kind, fmt = next(((k, f) for k, f in FORMATS if k in wanted), FORMATS[2])
            if prepared.algebra.name == "AskQuery" and fmt in ("csv", "tsv"):
                kind, fmt = FORMATS[2]
            defaults, named = params.get("default-graph-uri", []), params.get("named-graph-uri", [])
            if any(g not in held for g in defaults + named):
                return self.reply(400, "text/plain", b"a protocol dataset graph is not held by this endpoint")
            if (defaults or named) and prepared.algebra.datasetClause:
                return self.reply(400, "text/plain", b"protocol dataset parameters and dataset clauses together are not supported")
            target = view(defaults, named) if defaults or named else data
            future = pool.submit(lambda: target.query(prepared).serialize(format=fmt))
            try:
                body = future.result(timeout=args.timeout)
            except concurrent.futures.TimeoutError:
                status, kind, body = 503, "text/plain", f"query timeout after {args.timeout} s".encode()
            except Exception as error:
                status, kind, body = 500, "text/plain", f"query error: {type(error).__name__}: {error}".encode()
            else:
                status = 200
            print(f"{status} {len(body)} bytes {round((time.monotonic() - started) * 1000)} ms", file=sys.stderr, flush=True)
            return self.reply(status, kind, body)

        def do_GET(self):
            self.answer(parse_qs(self.path.partition("?")[2]))

        def do_POST(self):
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
                return self.reply(415, "text/plain", b"form-encoded POST only")
            length = int(self.headers.get("Content-Length") or 0)
            self.answer(parse_qs(self.rfile.read(length).decode("utf-8")))

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
