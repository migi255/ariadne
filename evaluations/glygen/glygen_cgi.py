"""Transport adapter for GlyGen's SPARQL web form (evaluation tooling, not Ariadne's core).

sparql.glygen.org serves no SPARQL protocol endpoint (GET /sparql is 404, probed 2026-10-16). Its web page
posts ``injson={"qs": QUERY, "format": "JSON"}`` to ``/cgi-bin/get_triples.py``, which answers
``{"taskstatus": 1, "errormsg": "", "triples": <SPARQL 1.1 JSON results>, "ntriples": N}`` from Virtuoso.

This module is only the upstream leg of the evaluation gateway (``"transport": "glygen-cgi"``). The gateway has
already parsed the query, checked its form, graphs and budget, and logs the outcome; this leg sends the same text
unchanged and returns a standard SPARQL result, or raises ``UpstreamFailure``. Because the form hides what a
protocol endpoint would show, it fails closed where the protocol transport relies on Virtuoso's signals:

- no dataset parameters can be sent, so the gateway refuses "dataset" scope mode with this transport;
- the form fails every ASK ("query failed!", 2026-10-16), so only SELECT is admitted; the gateway refuses ASK
  rather than rewrite it, because the text sent must be the text it validated;
- the form handles lines by text: a line that begins with LIMIT fails ("query failed!"), while "} LIMIT 100" works
  (2026-10-16). Since the form evidently rewrites such lines for its own paging, any line beginning with LIMIT or
  OFFSET is refused before it is counted, so no paging rewrite can change a query's meaning silently;
- the form ignores FROM: a FROM of another graph still returned this graph's triples (2026-10-16), so only strict
  scope (GRAPH <iri>, or a pinned graph variable) may be used with this transport;
- no ``timeout`` hint and no ``X-SQL-State`` / ``X-SPARQL-MaxRows`` headers reach us, so a result whose row
  count reaches the configured ``transport_row_cap`` (the endpoint's measured cap) is withheld as possibly
  truncated; partial "anytime" answers cannot be detected and are a documented residual risk;
- the answer must have the shape the query implies: exactly the query's projected variables, every binding
  using only those, with well-formed RDF term cells.
"""

import csv
import io
import json
import re
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery

TERM_TYPES = {"uri", "literal", "typed-literal", "bnode"}
TIMEOUT_MARKERS = ("S1T00", "SR171", "timed out", "Timeout", "timeout")
WRAPPER_SLACK = 8  # The form pretty-prints its wrapper; read up to this multiple of the byte limit, then re-check.


UpstreamFailure = None  # The gateway's exception class, set by the gateway when it loads this transport.


class GlyGenCGITransport:
    dataset_parameters = False
    query_forms = ("SelectQuery",)

    def __init__(self, config, opener):
        cap = config.get("transport_row_cap")
        if type(cap) is not int or cap < 1:
            raise ValueError("glygen-cgi needs transport_row_cap: the endpoint's measured row cap")
        if config.get("scope_mode") != "strict":
            raise ValueError("glygen-cgi needs strict scope: the GlyGen form ignores FROM")
        self.config, self.opener, self.row_cap = config, opener, cap

    def refusal(self, query):
        if re.search(r"(?im)^[ \t]*(LIMIT|OFFSET)\b", query):
            return ("the GlyGen form mishandles a line that begins with LIMIT or OFFSET; "
                    "put LIMIT/OFFSET on the same line as the closing brace, e.g. '} LIMIT 100'")
        return None

    def send(self, query, dataset, accept):
        failure = UpstreamFailure
        if dataset:
            raise failure(502, "unsupported", "the GlyGen form takes no dataset parameters")
        if accept not in ("application/sparql-results+json", "text/csv"):
            raise failure(406, "unsupported", "this endpoint is served as SPARQL JSON or CSV only")
        config, limit = self.config, self.config["max_response_bytes"]
        form = urlencode({"injson": json.dumps({"qs": query, "format": "JSON"})}).encode("utf-8")
        request = Request(config["upstream"], data=form, method="POST",
                          headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
                                   "Accept-Encoding": "identity", "User-Agent": "ariadne-eval-gateway/0.1"})
        try:
            with self.opener.open(request, timeout=config["server_timeout_seconds"] + config["client_grace_seconds"]) as response:
                raw = response.read(limit * WRAPPER_SLACK + 1)
        except HTTPError as error:
            text = error.read(4096).decode("utf-8", "replace")
            if any(marker in text for marker in TIMEOUT_MARKERS):
                raise failure(504, "server_timeout", "the endpoint cancelled the query at its time limit") from None
            raise failure(502, "upstream_error", f"endpoint error {error.code}: {text[:500]}") from None
        except (TimeoutError, socket.timeout):
            raise failure(504, "client_timeout", "no answer within the gateway's time limit; "
                          "the endpoint may still be running the query") from None
        except (URLError, OSError) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise failure(504, "client_timeout", "no answer within the gateway's time limit") from None
            raise failure(502, "unreachable", "endpoint unreachable") from None
        if len(raw) > limit * WRAPPER_SLACK:
            raise failure(413, "too_large", f"result exceeds {limit} bytes; narrow the query or add LIMIT")
        try:
            wrapper = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise failure(502, "malformed", "the GlyGen form returned no JSON") from None
        if not isinstance(wrapper, dict) or wrapper.get("taskstatus") != 1:
            message = str(wrapper.get("errormsg", "") if isinstance(wrapper, dict) else "")[:500]
            if any(marker in message for marker in TIMEOUT_MARKERS):
                raise failure(504, "server_timeout", "the endpoint cancelled the query at its time limit")
            raise failure(502, "upstream_error", "endpoint error: " + (message or "unknown"))
        result = wrapper.get("triples")
        reason = check_result(query, result)
        if reason:
            raise failure(502, "malformed", "the GlyGen form's answer does not match the query: " + reason)
        rows = result.get("results", {}).get("bindings", ())
        if len(rows) >= self.row_cap:
            raise failure(413, "server_truncated", f"the result reached the endpoint's row cap of {self.row_cap} and may "
                          "be truncated; narrow the query, aggregate or add a smaller LIMIT")
        if accept == "text/csv":
            body = to_csv(result).encode("utf-8")
        else:
            result = {"head": result["head"], "results": result["results"]}
            body = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(body) > limit:
            raise failure(413, "too_large", f"result exceeds {limit} bytes; narrow the query or add LIMIT")
        return (accept + "; charset=utf-8" if accept == "text/csv" else accept), body


def check_result(query, result):
    """None if ``result`` is a well-formed SPARQL JSON answer of the shape ``query`` implies, else a reason."""
    algebra = translateQuery(parseQuery(query)).algebra
    if not isinstance(result, dict) or not isinstance(result.get("head"), dict):
        return "no SPARQL results object"
    if algebra.name != "SelectQuery" or "boolean" in result:
        return "a boolean answer to a SELECT query"
    names = result["head"].get("vars")
    expected = {str(v) for v in algebra.get("PV", ())}
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names) or len(set(names)) != len(names):
        return "malformed head.vars"
    if set(names) != expected:
        return f"variables {sorted(names)} instead of {sorted(expected)}"
    rows = result.get("results", {}).get("bindings") if isinstance(result.get("results"), dict) else None
    if not isinstance(rows, list):
        return "no results.bindings list"
    for row in rows:
        if not isinstance(row, dict) or not set(row) <= expected:
            return "a binding outside the projected variables"
        for cell in row.values():
            if (not isinstance(cell, dict) or cell.get("type") not in TERM_TYPES or not isinstance(cell.get("value"), str)
                    or not set(cell) <= {"type", "value", "datatype", "xml:lang"}):
                return "a malformed RDF term cell"
    return None


def to_csv(result):
    """SPARQL 1.1 Query Results CSV: header of variable names, one line per row, CRLF line ends."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    names = result["head"]["vars"]
    writer.writerow(names)
    for row in result["results"]["bindings"]:
        writer.writerow([("_:" + row[n]["value"]) if n in row and row[n]["type"] == "bnode"
                         else row[n]["value"] if n in row else "" for n in names])
    return out.getvalue()
