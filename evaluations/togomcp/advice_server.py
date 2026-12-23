"""Stdio MCP server exposing Ariadne's query-time advice over one frozen knowledge package (evaluation tooling).

    advice_server.py PACKAGE.json LOG.jsonl

Two tools, both read-only over the package file: `ariadne_advise_sparql` returns concise, evidence-backed structural
advice on a draft SPARQL query (it never runs, rewrites or authorizes the query), and `ariadne_get_evidence`
returns one Finding's full entry. The server has no network use and reads no other file. Every call is logged
(time, tool, query hash, advice kinds and Findings, characters returned, latency) for the evaluation's measures.
Stdlib only, apart from Ariadne itself.
"""

import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from ariadne.advice import advise, evidence  # noqa: E402

TOOLS = [
    {"name": "ariadne_advise_sparql",
     "description": ("Ariadne advisory evidence for a draft SPARQL query against this database's authorized graphs. "
                     "Returns a few short, evidence-backed structural notes (predicates or classes absent from a graph's "
                     "exhaustive inventory, alternative-route coverage, identifier and value forms, known routes), each "
                     "with a Finding id. Advice only: it does not run, rewrite or authorize the query, and states no "
                     "scientific meaning."),
     "inputSchema": {"type": "object", "properties": {"sparql_query": {"type": "string"}}, "required": ["sparql_query"]}},
    {"name": "ariadne_get_evidence",
     "description": "The full evidence entry (structure, evidence class, freshness, receipts) of one Ariadne Finding id.",
     "inputSchema": {"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"]}},
]
for tool in TOOLS:  # The same result-size annotation as every other tool in these studies.
    tool["_meta"] = {"anthropic/maxResultSizeChars": 200000}


def main(package_path, log_path):
    package = json.loads(Path(package_path).read_text(encoding="utf-8"))
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, ident = message.get("method"), message.get("id")
        if ident is None:  # Notifications need no reply.
            continue
        if method == "initialize":
            result = {"protocolVersion": message.get("params", {}).get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "ariadne-advice", "version": "0.1"}}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name, args = message["params"].get("name"), message["params"].get("arguments") or {}
            started = time.monotonic()
            record = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "tool": name}
            try:
                if name == "ariadne_advise_sparql":
                    query = str(args.get("sparql_query", ""))
                    answer = advise(package, query)
                    record.update(query_sha256=hashlib.sha256(query.encode()).hexdigest(),
                                  advice=[[a["kind"], a["finding"]] for a in answer["advice"]], omitted=answer["omitted"])
                elif name == "ariadne_get_evidence":
                    answer = evidence(package, str(args.get("finding_id", ""))) or {"error": "no such Finding in this package"}
                    record["finding"] = args.get("finding_id")
                else:
                    raise ValueError("unknown tool")
                text, error = json.dumps(answer, ensure_ascii=False), False
            except Exception as failure:  # A query the parser cannot read gets an error, never a guess.
                text, error = json.dumps({"error": f"{type(failure).__name__}: {failure}"[:500]}), True
            record.update(chars=len(text), error=error, latency_ms=round((time.monotonic() - started) * 1000, 1))
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
            result = {"content": [{"type": "text", "text": text}], "isError": error}
        elif method == "ping":
            result = {}
        else:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "method not found"}}) + "\n")
            sys.stdout.flush()
            continue
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
