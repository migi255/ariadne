"""The native GlyGen condition's tooling: the counting CONNECT proxy, the all-tools filter, and its MCP config (offline)."""

import importlib.util
import json
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest

TOOLS = Path(__file__).parents[1] / "evaluations"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


proxy = load("api_proxy", TOOLS / "glygen" / "api_proxy.py")


class Echo(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self):
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                while data := self.request.recv(1024):
                    self.request.sendall(data.upper())
        super().__init__(("127.0.0.1", 0), Handler)


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.echo = Echo()
        threading.Thread(target=self.echo.serve_forever, daemon=True).start()
        self.addCleanup(self.echo.shutdown)
        self.allow = f"127.0.0.1:{self.echo.server_address[1]}"
        self.sock, self.log = str(Path(self.temp.name) / "p.sock"), str(Path(self.temp.name) / "p.jsonl")
        server = proxy.serve(self.sock, self.log, 2, self.allow)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

    def tunnel(self, target, payload=b"hello"):
        client = socket.socket(socket.AF_UNIX)
        client.settimeout(5)
        client.connect(self.sock)
        client.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        head = client.recv(1024)
        if b" 200 " not in head.split(b"\r\n")[0]:
            client.close()
            return head.split(b"\r\n")[0].decode()
        client.sendall(payload)
        reply = client.recv(1024)
        client.close()
        return reply

    def records(self):
        return [json.loads(line) for line in Path(self.log).read_text().splitlines()]

    def test_only_the_allowed_target_within_the_budget_is_tunnelled_and_every_tunnel_logged(self):
        self.assertIn("403", self.tunnel("evil.example:443"))
        self.assertEqual(self.tunnel(self.allow), b"HELLO")
        self.assertEqual(self.tunnel(self.allow), b"HELLO")
        self.assertIn("403", self.tunnel(self.allow))  # Budget of 2 used up.
        for _ in range(50):
            if sum(r.get("outcome") == "ok" for r in self.records()) == 2:
                break
            threading.Event().wait(0.05)
        records = self.records()
        self.assertEqual([r["decision"] for r in records].count("refused"), 2)
        ok = [r for r in records if r.get("outcome") == "ok"]
        self.assertEqual((len(ok), all(r["counted"] for r in ok), sum(r["bytes"] for r in ok)), (2, True, 10))
        reasons = [r["reason"] for r in records if r["decision"] == "refused"]
        self.assertTrue(any("only CONNECT" in r for r in reasons) and any("budget" in r for r in reasons))


class FilterTests(unittest.TestCase):
    def test_all_annotates_every_tool_and_the_default_only_get_mie_file(self):
        listing = json.dumps({"result": {"tools": [{"name": "get_MIE_file"}, {"name": "search_glycans"}]}}) + "\n"
        for flags, expected in (([], [True, False]), (["--all"], [True, True])):
            out = subprocess.run([sys.executable, "-I", str(TOOLS / "togomcp" / "mcp_filter.py"), *flags],
                                 input=listing, capture_output=True, text=True, check=True).stdout
            tools = json.loads(out)["result"]["tools"]
            self.assertEqual(["_meta" in t for t in tools], expected)


class NativeConfigTests(unittest.TestCase):
    def test_the_native_condition_gets_only_the_native_server_and_the_author_gets_both(self):
        with tempfile.TemporaryDirectory() as runs, tempfile.TemporaryDirectory() as sessions:
            Path(runs, "study.json").write_text(json.dumps({
                "database": "glygen", "label": "GlyGen", "native": "A", "native_budget": 30,
                "native_server": "evaluations/glygen/serve_native.sh", "native_authoring": {"author-QG": 80},
                "prompt": "Answer about {label}.\n\nQuestion: "}))
            Path(runs, "assignments.json").write_text(json.dumps({"trials": {"t01": ["A", "q1"], "t02": ["C", "q1"]}}))
            (Path(runs) / "mcp").mkdir()
            os.environ.update(EVAL_RUNS=runs, EVAL_SESSIONS=sessions)
            self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("EVAL_RUNS", "EVAL_SESSIONS")])
            w = load("eval_workspace_glygen", TOOLS / "togomcp" / "workspace.py")
            native = json.loads(w.mcp_config("t01").read_text())["mcpServers"]
            self.assertEqual((list(native), native["glygen"]["args"]), (["glygen"], ["t01", "30"]))
            self.assertTrue(native["glygen"]["command"].endswith("evaluations/glygen/serve_native.sh"))
            togo = json.loads(w.mcp_config("t02").read_text())["mcpServers"]
            self.assertEqual((list(togo), togo["togomcp"]["args"]), (["togomcp"], ["C", "t02"]))
            author = json.loads(w.mcp_config("author-QG").read_text())["mcpServers"]
            self.assertEqual((sorted(author), author["togomcp"]["args"], author["glygen"]["args"]),
                             (["glygen", "togomcp"], ["B", "author-QG", "80"], ["author-QG-native", "80"]))
            self.assertEqual(author["glygen"]["env"], {"EVAL_RUNS": runs})


if __name__ == "__main__":
    unittest.main()
