"""Evaluation gateway for the TogoMCP proof of concept: security properties against a mocked upstream; offline."""

import http.client
import http.server
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs, urlencode

TOOLS = Path(__file__).parents[1] / "evaluations" / "togomcp"
_spec = importlib.util.spec_from_file_location("eval_gateway", TOOLS / "gateway.py")
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)

ALLOWED = ("http://example.org/g/a", "http://example.org/g/b")
P = "PREFIX p: <http://example.org/p/> "


class Upstream(http.server.ThreadingHTTPServer):
    """Mock SPARQL endpoint recording every request it receives."""
    def __init__(self):
        self.seen, self.behaviour = [], "ok"
        outer = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                outer.seen.append({"form": parse_qs(body), "accept": self.headers.get("Accept"), "path": self.path})
                mode = outer.behaviour
                if mode == "sleep":
                    time.sleep(3)
                if mode == "server_timeout":
                    return self.reply(500, b"Virtuoso S1T00 Error SR171: Transaction timed out")
                if mode == "large":
                    return self.reply(200, b"x\n" + b"1\n" * 5000)
                headers = {"X-SQL-State": "S1TAT"} if mode == "partial" else {"X-SPARQL-MaxRows": "10000"} if mode == "truncated" else {}
                self.reply(200, b"s\nhttp://example.org/x\n", headers)
            def reply(self, status, body, headers=None):
                self.send_response(status)
                self.send_header("Content-Type", "text/csv")
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        super().__init__(("127.0.0.1", 0), Handler)


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("relay")
        self.path = path
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.upstream = Upstream()
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.addCleanup(self.upstream.shutdown)
        self.start()

    def start(self, **changes):
        config = {"upstream": f"http://127.0.0.1:{self.upstream.server_address[1]}/sparql", "proxy": None,
                  "allow_graphs": list(ALLOWED), "scope_mode": "dataset", "max_queries": 5,
                  "max_response_bytes": 1000, "server_timeout_seconds": 1, "client_grace_seconds": 1} | changes
        path = Path(self.temp.name) / "gateway.json"
        path.write_text(json.dumps(config))
        self.socket, self.log = str(Path(self.temp.name) / "g.sock"), str(Path(self.temp.name) / "g.jsonl")
        server = gateway.serve(str(path), self.socket, self.log)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

    def ask(self, query, extra=()):
        connection = UnixConnection(self.socket)
        connection.request("POST", "/sparql", urlencode([("query", query), *extra]),
                           {"Content-Type": "application/x-www-form-urlencoded", "Accept": "text/csv"})
        response = connection.getresponse()
        return response.status, response.read().decode()

    def records(self):
        return [json.loads(line) for line in Path(self.log).read_text().splitlines()]

    def test_pinned_read_query_is_forwarded_once_to_the_fixed_upstream_and_logged(self):
        status, body = self.ask(P + "SELECT ?s WHERE { GRAPH <http://example.org/g/a> { ?s p:x ?o } } LIMIT 5")
        self.assertEqual((status, body), (200, "s\nhttp://example.org/x\n"))
        [seen] = self.upstream.seen
        self.assertEqual((seen["path"], seen["accept"], seen["form"]["timeout"]), ("/sparql", "text/csv", ["1000"]))
        self.assertNotIn("default-graph-uri", seen["form"])  # Fully pinned: nothing injected.
        [record] = self.records()
        self.assertEqual((record["decision"], record["outcome"], record["rows"], record["counted"]), ("forwarded", "ok", 1, True))

    def test_updates_service_and_out_of_scope_graphs_are_refused_everywhere_without_reaching_upstream(self):
        outside = "<http://example.org/g/secret>"
        refused = {
            "insert": "INSERT DATA { <http://x> <http://y> <http://z> }",
            "drop": "DROP GRAPH <http://example.org/g/a>",
            "load": "LOAD <http://example.org/data.ttl>",
            "service": "SELECT * WHERE { SERVICE <http://other/sparql> { ?s ?p ?o } }",
            "nested service": P + "SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s p:x ?o } OPTIONAL { SERVICE <http://other/sparql> { ?o ?p ?z } } }",
            "graph": f"SELECT * WHERE {{ GRAPH {outside} {{ ?s ?p ?o }} }}",
            "optional": f"SELECT * WHERE {{ GRAPH <http://example.org/g/a> {{ ?s ?p ?o }} OPTIONAL {{ GRAPH {outside} {{ ?o ?q ?z }} }} }}",
            "union": f"SELECT * WHERE {{ {{ GRAPH <http://example.org/g/a> {{ ?s ?p ?o }} }} UNION {{ GRAPH {outside} {{ ?s ?p ?o }} }} }}",
            "minus": f"SELECT * WHERE {{ GRAPH <http://example.org/g/a> {{ ?s ?p ?o }} MINUS {{ GRAPH {outside} {{ ?s ?p ?o }} }} }}",
            "subquery": f"SELECT * WHERE {{ {{ SELECT ?s WHERE {{ GRAPH {outside} {{ ?s ?p ?o }} }} }} }}",
            "exists": f"SELECT * WHERE {{ GRAPH <http://example.org/g/a> {{ ?s ?p ?o }} FILTER EXISTS {{ GRAPH {outside} {{ ?s ?q ?z }} }} }}",
            "values": f"SELECT * WHERE {{ VALUES ?g {{ <http://example.org/g/a> {outside} }} GRAPH ?g {{ ?s ?p ?o }} }}",
            "from": f"SELECT * FROM {outside} WHERE {{ ?s ?p ?o }}",
            "from named": f"SELECT * FROM NAMED {outside} WHERE {{ GRAPH ?g {{ ?s ?p ?o }} }}",
            "describe": "DESCRIBE <http://example.org/x>",
            "construct": "CONSTRUCT { ?s ?p ?o } WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } }",
            "virtuoso pragma": "DEFINE input:default-graph-uri <http://example.org/g/secret> SELECT * WHERE { ?s ?p ?o }",
            "unparsable": "SELECT * WHERE { ?s ?p }",
        }
        for name, query in refused.items():
            with self.subTest(name):
                status, body = self.ask(query)
                self.assertEqual(status, 403, body)
                self.assertIn("refused", body)
        for extra in ([("default-graph-uri", "http://example.org/g/secret")], [("named-graph-uri", "http://example.org/g/secret")],
                      [("query", "ASK {}")]):
            with self.subTest(extra=extra[0][0]):
                self.assertEqual(self.ask("ASK { GRAPH <http://example.org/g/a> { ?s ?p ?o } }", extra)[0], 400)
        self.assertEqual(self.upstream.seen, [])

    def test_unscoped_patterns_get_the_allowlist_as_dataset_or_are_refused_in_strict_mode(self):
        status, _ = self.ask(P + "SELECT * WHERE { ?s p:x ?o OPTIONAL { GRAPH ?g { ?o p:y ?z } } } LIMIT 3")
        self.assertEqual(status, 200)
        form = self.upstream.seen[-1]["form"]
        self.assertEqual((form["default-graph-uri"], form["named-graph-uri"]), (list(ALLOWED), list(ALLOWED)))
        self.assertEqual(self.ask(P + "SELECT * FROM <http://example.org/g/b> WHERE { ?s p:x ?o }")[0], 200)
        self.assertNotIn("default-graph-uri", self.upstream.seen[-1]["form"])  # The query's own, allowed dataset.
        self.assertEqual(self.ask(P + "SELECT * FROM <http://example.org/g/b> WHERE { GRAPH ?g { ?s p:x ?o } }")[0], 403)
        self.start(scope_mode="strict")
        before = len(self.upstream.seen)
        for query in ("SELECT * WHERE { ?s ?p ?o }", "SELECT * WHERE { GRAPH ?g { ?s ?p ?o } }",
                      # A graph variable is admitted only when a top-level VALUES pins it to allowlisted IRIs.
                      "SELECT * WHERE { VALUES ?g { <http://example.org/g/a> <http://other> } GRAPH ?g { ?s ?p ?o } }",
                      "SELECT * WHERE { VALUES (?g ?x) { (<http://example.org/g/a> 1) (UNDEF 2) } GRAPH ?g { ?s ?p ?o } }",
                      "SELECT * WHERE { VALUES ?g { <http://example.org/g/a> } GRAPH ?h { ?s ?p ?o } }",
                      "SELECT * WHERE { { VALUES ?g { <http://example.org/g/a> } } UNION { GRAPH ?g { ?s ?p ?o } } }",
                      "SELECT * WHERE { OPTIONAL { VALUES ?g { <http://example.org/g/a> } } GRAPH ?g { ?s ?p ?o } }",
                      "SELECT * WHERE { GRAPH ?g { ?s ?p ?o } } VALUES ?g { <http://example.org/g/a> }",
                      "SELECT ?n WHERE { VALUES ?g { <http://example.org/g/a> } "
                      "{ SELECT (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } } } }",
                      "SELECT * WHERE { VALUES ?g { <http://example.org/g/a> } GRAPH ?g { ?s ?p ?o } ?o ?q ?z }",
                      "SELECT * FROM <http://example.org/g/a> WHERE { ?s ?p ?o }",
                      "SELECT * FROM NAMED <http://example.org/g/a> WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } }",
                      "SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } OPTIONAL { ?o ?q ?z } }",
                      "SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } FILTER EXISTS { ?o ?q ?z } }"):
            self.assertEqual(self.ask(query)[0], 403, query)
        self.assertEqual(len(self.upstream.seen), before)  # Nothing reached the endpoint, and nothing was injected.
        self.assertEqual(self.ask("SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } "
                                  "OPTIONAL { GRAPH <http://example.org/g/b> { ?o ?q ?z } } } LIMIT 1")[0], 200)
        self.assertNotIn("default-graph-uri", self.upstream.seen[-1]["form"])
        pinned = ("SELECT DISTINCT ?n ?g ?p ?d ?m WHERE { VALUES ?n { <http://example.org/x> } "  # Ariadne's expansion form.
                  "VALUES ?g { <http://example.org/g/a> <http://example.org/g/b> } "
                  "{ GRAPH ?g { ?n ?p ?m } BIND(\"out\" AS ?d) } UNION { GRAPH ?g { ?m ?p ?n } BIND(\"in\" AS ?d) } "
                  "OPTIONAL { GRAPH ?g { ?m ?q ?r } } FILTER NOT EXISTS { GRAPH ?g { ?m ?q ?n } } } LIMIT 65")
        self.assertEqual(self.ask(pinned)[0], 200)
        self.assertEqual(self.upstream.seen[-1]["form"]["query"], [pinned])  # Unchanged, with no dataset added.
        self.assertNotIn("default-graph-uri", self.upstream.seen[-1]["form"])
        self.assertEqual(self.ask("ASK {}")[0], 200)  # TogoMCP's liveness probe (an empty group) must not crash the scope check.

    def test_from_mode_admits_standard_from_pinning_but_nothing_unpinned_or_outside(self):
        cfg = {"allow_graphs": list(ALLOWED), "scope_mode": "from"}
        admitted = [
            "SELECT * FROM <http://example.org/g/a> WHERE { ?s ?p ?o }",
            "SELECT * FROM <http://example.org/g/a> FROM <http://example.org/g/b> WHERE { ?s ?p ?o OPTIONAL { ?o ?q ?z } }",
            "SELECT * FROM NAMED <http://example.org/g/a> WHERE { GRAPH ?g { ?s ?p ?o } }",
            "SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } }",
            'PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> SELECT * FROM <http://example.org/g/a> WHERE '
            '{ ?s rdfs:label ?l . ?l bif:contains "\'Lectin\'" }',
        ]
        refused = [
            "SELECT * WHERE { ?s ?p ?o }",
            "SELECT * WHERE { GRAPH ?g { ?s ?p ?o } }",
            "SELECT * FROM <http://example.org/g/a> WHERE { GRAPH ?g { ?s ?p ?o } }",
            "SELECT * FROM <http://example.org/g/secret> WHERE { ?s ?p ?o }",
            "SELECT * FROM <http://example.org/g/a> WHERE { ?s ?p ?o FILTER(bif:exec(?o)) }",
            "SELECT * FROM <http://example.org/g/a> WHERE { ?s ?p ?o FILTER(sql:anything(?o)) }",
        ]
        for query in admitted:
            self.assertEqual(gateway.check(query, cfg), ({}, None), query)  # Nothing injected.
        for query in refused:
            self.assertIsNotNone(gateway.check(query, cfg)[1], query)
        self.assertIsNone(gateway.check('SELECT * FROM <http://example.org/g/a> WHERE { ?s ?p "bif:exec in a string" }', cfg)[1])

    def test_query_budget_size_cap_and_three_kinds_of_timeout(self):
        query = "SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } }"
        for _ in range(5):
            self.assertEqual(self.ask(query)[0], 200)
        self.assertEqual(self.ask("ASK {}")[0], 200)  # TogoMCP's liveness probe reads nothing and is not counted.
        self.assertEqual(self.ask(query)[0], 429)
        self.start()  # A restarted gateway keeps the session's count from its log.
        self.assertEqual(self.ask(query)[0], 429)
        Path(self.log).unlink()
        self.start()
        for behaviour, status, outcome in (("large", 413, "too_large"), ("partial", 504, "server_partial"),
                                           ("truncated", 413, "server_truncated"),
                                           ("server_timeout", 504, "server_timeout"), ("sleep", 504, "client_timeout")):
            with self.subTest(behaviour):
                self.upstream.behaviour = behaviour
                code, body = self.ask(query)
                self.assertEqual(code, status, body)
                self.assertNotIn("http://example.org/x", body)  # Nothing partial or oversized reaches the model.
                self.assertEqual(self.records()[-1]["outcome"], outcome)

    def test_liveness_probe_does_not_wait_behind_a_slow_query(self):
        self.upstream.behaviour = "sleep"  # The mock takes 3 s; the gateway's limit is 2 s here.
        slow = threading.Thread(target=self.ask, args=("SELECT * WHERE { GRAPH <http://example.org/g/a> { ?s ?p ?o } }",))
        slow.start()
        time.sleep(0.3)
        self.upstream.behaviour = "ok"
        started = time.monotonic()
        self.assertEqual(self.ask("ASK {}")[0], 200)
        self.assertLess(time.monotonic() - started, 1.0)  # Answered while the slow query is still running.
        slow.join()

    def test_operator_budget_override(self):
        path = Path(self.temp.name) / "override.json"
        path.write_text(json.dumps({"upstream": f"http://127.0.0.1:{self.upstream.server_address[1]}/sparql", "proxy": None,
                                    "allow_graphs": list(ALLOWED), "scope_mode": "dataset", "max_queries": 5,
                                    "max_response_bytes": 1000, "server_timeout_seconds": 1, "client_grace_seconds": 1}))
        self.socket, self.log = str(Path(self.temp.name) / "o.sock"), str(Path(self.temp.name) / "o.jsonl")
        server = gateway.serve(str(path), self.socket, self.log, max_queries=1)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        query = "ASK { GRAPH <http://example.org/g/a> { ?s ?p ?o } }"
        self.assertEqual([self.ask(query)[0], self.ask(query)[0]], [200, 429])
        with self.assertRaises(ValueError):
            gateway.serve(str(path), str(Path(self.temp.name) / "z.sock"), self.log, max_queries=0)

    def test_environment_proxies_are_ignored_and_the_configuration_fails_closed(self):
        os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = "http://127.0.0.1:9"
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("HTTP_PROXY", "http_proxy")])
        self.start()
        self.assertEqual(self.ask("ASK { GRAPH <http://example.org/g/a> { ?s ?p ?o } }")[0], 200)
        base = {"upstream": "http://127.0.0.1:1/sparql", "proxy": None, "allow_graphs": ["http://g"], "scope_mode": "dataset",
                "max_queries": 1, "max_response_bytes": 1, "server_timeout_seconds": 1, "client_grace_seconds": 1}
        path = Path(self.temp.name) / "bad.json"
        for change in ({"upstream": ""}, {"allow_graphs": []}, {"scope_mode": "open"}, {"max_queries": 0},
                       {"upstream": "file:///etc/passwd"}):
            with self.subTest(change=change):
                path.write_text(json.dumps(base | change))
                with self.assertRaises(ValueError):
                    gateway.load_config(str(path))


@unittest.skipUnless(shutil.which("unshare") and subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0,
                     "unprivileged network namespaces unavailable")
class NamespaceTests(unittest.TestCase):
    def test_inside_the_namespace_only_the_relayed_gateway_is_reachable(self):
        with tempfile.TemporaryDirectory() as temp:
            sock = os.path.join(temp, "g.sock")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(sock)
            server.listen(1)
            def answer():
                connection, _ = server.accept()
                connection.recv(1024)
                connection.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\nok")
                connection.close()
            threading.Thread(target=answer, daemon=True).start()
            probe = (
                "import socket, time, urllib.request\n"
                "out = []\n"
                "for host, port in [('1.1.1.1', 443), ('127.0.0.1', 1055), ('100.100.100.100', 53), ('172.17.0.1', 80)]:\n"
                "    s = socket.socket(); s.settimeout(2)\n"
                "    try: s.connect((host, port)); out.append('open')\n"
                "    except OSError: out.append('blocked')\n"
                "time.sleep(0.5)\n"
                "out.append(urllib.request.urlopen('http://127.0.0.1:18999/sparql', timeout=5).read().decode())\n"
                "print(','.join(out))\n")
            result = subprocess.run(
                ["unshare", "-rn", "sh", "-c", 'ip link set lo up && { python3 -I "$0" 18999 "$1" >/dev/null 2>&1 & } && python3 -I -c "$2"',
                 str(TOOLS / "relay.py"), sock, probe], capture_output=True, text=True, timeout=60)
            server.close()
            self.assertEqual(result.stdout.strip(), "blocked,blocked,blocked,blocked,ok", result.stderr)


    def test_sandbox_hides_credentials_sockets_projects_and_processes(self):
        root = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as trial, tempfile.TemporaryDirectory() as empty:
            env = {"PATH": "/usr/bin:/bin", "SECRET_TOKEN": "must-not-leak", "SRC_VENV": empty, "SRC_UPSTREAM": empty,
                   "SRC_DATA": empty, "SRC_MIE": empty, "SRC_TOOLS": str(TOOLS), "SRC_TRIAL": trial, "PORT": "18996"}
            result = subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "--net", "--pid", "--fork",
                                     "--mount-proc", "--kill-child", str(TOOLS / "sandbox.sh"),
                                     "python3", "-I", "/mnt/tools/probe_fs.py", str(Path.home()), f"/run/user/{os.getuid()}"],
                                    env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            checks = json.loads(result.stdout)
            self.assertEqual(checks.pop("environment_variables"), ["HOME", "LANG", "PATH"])
            self.assertEqual({k for k, v in checks.items() if v}, set(), checks)  # Nothing sensitive is reachable.
            self.assertTrue(Path(root, "evaluations").exists())  # Outside the sandbox nothing was hidden or changed.

if __name__ == "__main__":
    unittest.main()
