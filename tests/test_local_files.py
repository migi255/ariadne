"""Operator-supplied RDF paths (package/lint CLI and the Ask web entry point) are read only as local files."""

import contextlib
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest import mock

from rdflib import Dataset, Graph

from ariadne import __main__ as cli, web
from ariadne.sparql import parse_local

FIXTURES = Path(__file__).parent / "fixtures"
REMOTE = "http://198.51.100.7/data.trig"  # TEST-NET-2: never routable.


class LocalFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.attempts = []
        refuse = lambda sock, address: self.attempts.append(address) or (_ for _ in ()).throw(OSError("network disabled"))
        patcher = mock.patch.object(socket.socket, "connect", refuse)
        patcher.start()
        self.addCleanup(patcher.stop)

    def cli(self, data):
        argv = ["ariadne", "package", str(Path(self.temp.name) / "evidence.sqlite"), data, "--source", "s", "--view", "v",
                "--graph", "urn:g:a"]
        stderr = io.StringIO()
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as exit:
            cli.main()
        return exit.exception.code, stderr.getvalue()

    def test_local_files_parse_exactly_as_rdflib_reads_them(self):
        for name, fmt, kind in (("graph_scope.trig", "trig", Dataset), ("bridges.trig", "trig", Dataset), ("source.nt", "nt", Graph)):
            expected = sorted(kind().parse(FIXTURES / name, format=fmt).quads() if kind is Dataset
                              else Graph().parse(FIXTURES / name, format=fmt))
            parsed = parse_local(kind(), FIXTURES / name, fmt)
            self.assertEqual(sorted(parsed.quads() if kind is Dataset else parsed), expected)
        relative = Path(self.temp.name) / "relative.ttl"
        relative.write_text("<a> <http://e.org/p> <b> .", encoding="utf-8")
        self.assertEqual(set(parse_local(Graph(), str(relative), "turtle")), set(Graph().parse(relative, format="turtle")))
        self.assertEqual(self.attempts, [])

    def test_the_cli_refuses_urls_and_fetching_formats_before_any_request(self):
        context = Path(self.temp.name) / "data.jsonld"
        context.write_text(json.dumps({"@context": "http://198.51.100.7/ctx.jsonld", "@id": "http://e.org/a", "name": "x"}))
        for data in (REMOTE, "https://198.51.100.7/data.nt", (FIXTURES / "graph_scope.trig").as_uri(), str(context),
                     str(Path(self.temp.name) / "missing.trig")):
            code, stderr = self.cli(data)
            self.assertEqual(code, 1, data)
            self.assertIn("Package failed: source, scope or store unavailable (ValueError)", stderr)
        self.assertEqual(self.attempts, [])

    def test_the_web_entry_point_refuses_a_url_graph_before_any_request(self):
        profile = Path(self.temp.name) / "profile.json"
        profile.write_text(json.dumps({"view": {"source": "s", "view": "v"}}), encoding="utf-8")
        for graph, message in ((REMOTE, "not a URL"), (str(Path(self.temp.name) / "missing.nt"), "not found")):
            argv = ["ariadne-web", "--graph", graph, "--profile", str(profile), "--artifacts", self.temp.name,
                    "--model-url", "http://127.0.0.1:9/v1", "--model", "m"]
            with mock.patch.object(sys, "argv", argv), self.assertRaisesRegex(ValueError, message):
                web.main()
        self.assertEqual(self.attempts, [])


if __name__ == "__main__":
    unittest.main()
