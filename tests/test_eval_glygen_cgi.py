"""The GlyGen web-form transport behind the evaluation gateway (offline, against a mock form script)."""

import http.client
import http.server
import importlib.util
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlencode

_spec = importlib.util.spec_from_file_location("eval_gateway", Path(__file__).parents[1] / "evaluations" / "togomcp" / "gateway.py")
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)

G = "http://sparql.glygen.org"
URI = {"type": "uri", "value": "http://glygen.org/glycan/G1"}


class Form(http.server.ThreadingHTTPServer):
    """Mock /cgi-bin/get_triples.py: records each injson and answers with the configured wrapper."""
    def __init__(self):
        self.seen, self.answer = [], None
        outer = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                outer.seen.append({"path": self.path, "keys": sorted(form), "injson": json.loads(form["injson"][0])})
                body = json.dumps(outer.answer, indent=4).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        super().__init__(("127.0.0.1", 0), Handler)


def wrapped(result):
    return {"taskstatus": 1, "errormsg": "", "triples": result, "ntriples": 0}


def select(names, rows):
    return wrapped({"head": {"link": [], "vars": names}, "results": {"distinct": False, "ordered": True, "bindings": rows}})


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("relay")
        self.path = path
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)


class GlyGenCGITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.form = Form()
        threading.Thread(target=self.form.serve_forever, daemon=True).start()
        self.addCleanup(self.form.shutdown)
        self.start()

    def config(self, **changes):
        return {"upstream": f"http://127.0.0.1:{self.form.server_address[1]}/cgi-bin/get_triples.py", "proxy": None,
                "transport": "glygen-cgi", "transport_row_cap": 3, "allow_graphs": [G], "scope_mode": "strict",
                "max_queries": 20, "max_response_bytes": 2000, "server_timeout_seconds": 2,
                "client_grace_seconds": 1} | changes

    def start(self, **changes):
        path = Path(self.temp.name) / "gateway.json"
        path.write_text(json.dumps(self.config(**changes)))
        self.socket, self.log = str(Path(self.temp.name) / "g.sock"), str(Path(self.temp.name) / "g.jsonl")
        server = gateway.serve(str(path), self.socket, self.log)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

    def ask(self, query, accept="application/sparql-results+json"):
        connection = UnixConnection(self.socket)
        connection.request("POST", "/sparql", urlencode([("query", query)]),
                           {"Content-Type": "application/x-www-form-urlencoded", "Accept": accept})
        response = connection.getresponse()
        return response.status, response.read().decode()

    def last(self):
        return json.loads(Path(self.log).read_text().splitlines()[-1])

    def test_the_validated_text_is_sent_unchanged_and_the_standard_result_is_unwrapped(self):
        query = f"PREFIX gly: <http://x/>\nSELECT ?g # comment\nWHERE {{ GRAPH <{G}> {{ ?g gly:p ?o }} }} LIMIT 2"
        self.form.answer = select(["g"], [{"g": URI}])
        status, body = self.ask(query)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body), {"head": {"link": [], "vars": ["g"]},
                                            "results": {"distinct": False, "ordered": True, "bindings": [{"g": URI}]}})
        [seen] = self.form.seen
        self.assertEqual((seen["path"], seen["keys"], seen["injson"]),
                         ("/cgi-bin/get_triples.py", ["injson"], {"qs": query, "format": "JSON"}))
        status, body = self.ask(query, "text/csv")
        self.assertEqual((status, body), (200, "g\r\nhttp://glygen.org/glycan/G1\r\n"))
        self.assertEqual(self.last()["rows"], 1)

    def test_a_line_beginning_with_limit_or_offset_is_refused_uncounted(self):  # The live form fails or re-pages it.
        self.form.answer = select(["g"], [{"g": URI}])
        for query in (f"SELECT ?g WHERE {{ GRAPH <{G}> {{ ?g ?p ?o }} }}\nLIMIT 5",
                      f"SELECT ?g WHERE {{ GRAPH <{G}> {{ ?g ?p ?o }} }} LIMIT 5\n  offset 5"):
            status, body = self.ask(query)
            self.assertEqual(status, 403)
            self.assertIn("same line as the closing brace", body)
        self.assertEqual((self.form.seen, json.loads(Path(self.log).read_text().splitlines()[-1]).get("counted")), ([], None))
        self.assertEqual(self.ask(f"SELECT ?g WHERE {{\n  GRAPH <{G}> {{ ?g ?p ?o }}\n}} LIMIT 5")[0], 200)

    def test_ask_is_refused_at_the_gateway_not_rewritten(self):  # The live form fails every ASK.
        status, body = self.ask(f"ASK {{ GRAPH <{G}> {{ ?s ?p ?o }} }}")
        self.assertEqual(status, 403)
        self.assertIn("SELECT ... LIMIT 1", body)
        self.assertEqual((self.form.seen, self.last()["decision"]), ([], "refused"))

    def test_answers_that_do_not_fit_the_query_are_withheld(self):
        query = f"SELECT ?g WHERE {{ GRAPH <{G}> {{ ?g ?p ?o }} }}"
        for answer in (select(["x"], []),                                       # another query's variables
                       select(["g"], [{"x": URI}]),                             # a binding outside the projection
                       select(["g"], [{"g": {"type": "uri"}}]),                 # a cell without a value
                       wrapped({"head": {"vars": ["g"]}, "boolean": True}),     # a boolean for a SELECT
                       {"taskstatus": 1, "errormsg": ""}):                      # no results at all
            with self.subTest(answer=answer):
                self.form.answer = answer
                status, body = self.ask(query)
                self.assertEqual(status, 502, body)
                self.assertEqual(self.last()["outcome"], "malformed")
                self.assertNotIn("G1", body)

    def test_errors_timeouts_row_cap_and_size_fail_closed(self):
        query = f"SELECT ?g WHERE {{ GRAPH <{G}> {{ ?g ?p ?o }} }}"
        cases = ((select(["g"], [{"g": URI}] * 3), 413, "server_truncated"),  # reaches the measured cap of 3
                 (select(["g"], [{"g": {"type": "literal", "value": "x" * 3000}}]), 413, "too_large"),
                 ({"taskstatus": 0, "errormsg": "Virtuoso 37000 Error SP030: syntax"}, 502, "upstream_error"),
                 ({"taskstatus": 0, "errormsg": "Virtuoso S1T00 Error SR171: Transaction timed out"}, 504, "server_timeout"))
        for answer, status, outcome in cases:
            with self.subTest(outcome=outcome):
                self.form.answer = answer
                code, body = self.ask(query)
                self.assertEqual((code, self.last()["outcome"]), (status, outcome), body)
                self.assertNotIn("G1", body)
        self.form.answer = select(["g"], [{"g": URI}] * 2)  # Below the cap: complete.
        self.assertEqual(self.ask(query)[0], 200)

    def test_gateway_checks_still_run_first_and_unsupported_configurations_fail_closed(self):
        before = len(self.form.seen)
        for query in ("SELECT ?s WHERE { ?s ?p ?o }",                                    # unpinned (strict)
                      "SELECT ?s WHERE { GRAPH <http://other> { ?s ?p ?o } }",           # off the allowlist
                      f"DESCRIBE <{G}>", f"INSERT DATA {{ GRAPH <{G}> {{ <a:b> <a:c> <a:d> }} }}"):
            with self.subTest(query=query):
                self.assertEqual(self.ask(query)[0], 403)
        self.assertEqual(len(self.form.seen), before)  # Nothing refused reaches the form.
        path = Path(self.temp.name) / "bad.json"
        for change in ({"scope_mode": "dataset"}, {"transport": "python:os.system"}):
            with self.subTest(change=change):
                path.write_text(json.dumps(self.config(**change)))
                with self.assertRaises(ValueError):
                    gateway.load_config(str(path))
        for change in ({"transport_row_cap": None}, {"transport_row_cap": 0}, {"scope_mode": "from"}):
            with self.subTest(change=change):
                path.write_text(json.dumps(self.config(**change)))
                with self.assertRaises(ValueError):
                    gateway.serve(str(path), str(Path(self.temp.name) / "z.sock"), str(Path(self.temp.name) / "z.jsonl"))


if __name__ == "__main__":
    unittest.main()
