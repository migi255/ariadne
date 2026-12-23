"""Stage 3 boundary tests; proposals are authored, not produced by a live model."""

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from rdflib import Graph

from ariadne.ask import AskRuntime
from ariadne.evidence import EvidenceStore
from ariadne.ir import parse_intent
from ariadne.provider import ModelError, OpenAICompatibleProvider, ScriptedProvider
from ariadne.sparql import LocalSource
from ariadne.web import make_server
from examples import VIEW, contextual, direct
from grounding import graph
from reference import evaluate, load_fixture


PROFILE = Path(__file__).resolve().parents[1] / "profiles/synthetic.json"


def proposal(intent, question):
    data = intent.model_dump(mode="json")
    data["question"] = question

    def spans(value):
        if isinstance(value, dict):
            if "origin" in value:
                value["origin"]["span"] = [0, len(question)]
            for child in value.values():
                spans(child)
        elif isinstance(value, list):
            for child in value:
                spans(child)

    spans(data)
    return data


def wrap(data):
    return json.dumps({"intent": data})


DIRECT = "Which glycans have a direct human organism annotation?"
CONTEXTUAL = "Which glycans have recorded human associations?"


class Stage3Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = LocalSource(VIEW, graph())
        self.root = Path(self.temp.name) / "query-artifacts"

    def runtime(self, responses):
        provider = ScriptedProvider(responses)
        return AskRuntime(self.source, provider, PROFILE, self.root), provider

    def test_known_fast_path_one_model_one_query_and_independent_meaning(self):
        runtime, provider = self.runtime([wrap(proposal(direct(), DIRECT))])
        states = []
        result = runtime.ask(DIRECT, on_state=states.append)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(provider.call_count, 1)
        self.assertEqual(self.source.query_count, 1)
        self.assertEqual(states, ["Interpreting", "Validating", "Querying endpoint", "Answering", "Complete"])
        self.assertIn("direct", result["message"])
        self.assertIn("untyped", result["message"])
        self.assertNotIn("contextual", result["message"])
        authored = parse_intent(json.dumps(proposal(direct(), DIRECT)))
        expected = evaluate(authored, load_fixture())
        self.assertEqual({row[0]["key"] for row in result["answer"]["values"]},
                         {row[0][2] for row in expected})

    def test_contextual_path_and_artifact_layout(self):
        runtime, provider = self.runtime([wrap(proposal(contextual(), CONTEXTUAL))])
        result = runtime.ask(CONTEXTUAL)
        self.assertEqual((provider.call_count, self.source.query_count), (1, 1))
        self.assertEqual(result["status"], "complete")
        run_id = result["run_id"]
        run_dir = self.root / run_id
        self.assertEqual({p.name for p in run_dir.iterdir()}, {
            "question.txt", "intent.json", "query.rq", "response.json", "result.json",
            "result.tsv", "answer.txt", "manifest.json", "evidence.sqlite"})
        manifest = runtime.inspect(run_id)
        self.assertEqual(manifest["source_view"], VIEW.model_dump())
        self.assertAlmostEqual((datetime.fromisoformat(manifest["expires_at"])
                                - datetime.fromisoformat(manifest["created_at"])).total_seconds(), 86400)
        store = EvidenceStore(run_dir / "evidence.sqlite", read_only=True)
        try:
            receipt = store.inspect(manifest["receipt_id"])
        finally:
            store.close()
        self.assertEqual(runtime.artifact(run_id, "query.rq").decode().strip(), receipt["request"]["sparql"])
        self.assertEqual(runtime.artifact(run_id, "response.json").decode(), receipt["raw_result"])
        self.assertEqual(json.loads(runtime.artifact(run_id, "result.json")), result["answer"])
        self.assertEqual(runtime.artifact(run_id, "answer.txt").decode().strip(), result["message"])
        self.assertEqual(len(result["answer"]["values"]), 2)
        self.assertIn("contextual", result["message"])
        self.assertIn("shared", result["message"])

    def test_signature_parameter_order_does_not_change_named_roles(self):
        reordered = proposal(direct(), DIRECT)
        reordered["signatures"][1]["parameters"].reverse()
        runtime, provider = self.runtime([wrap(reordered)])
        result = runtime.ask(DIRECT)
        self.assertEqual(result["status"], "complete")
        self.assertEqual((provider.call_count, self.source.query_count), (1, 1))

    def test_ambiguous_and_inferred_meaning_need_user_without_query(self):
        ambiguous = "Which glycans have human associations?"
        inferred = proposal(direct(), DIRECT)
        inferred["answer"]["where"]["items"][1]["origin"]["basis"] = "inferred"
        runtime, provider = self.runtime([wrap(proposal(direct(), ambiguous)), wrap(inferred)])
        first = runtime.ask(ambiguous)
        second = runtime.ask(DIRECT)
        self.assertEqual((first["status"], second["status"]), ("needs_user", "needs_user"))
        self.assertIn("direct", first["message"])
        self.assertIn("inferred", second["message"])
        self.assertEqual((provider.call_count, self.source.query_count), (2, 0))
        self.assertFalse(self.root.exists())

    def test_proposal_authority_attack_surface_fails_before_dispatch(self):
        base = proposal(direct(), DIRECT)
        variants = []
        for key, value in (("endpoint", "https://bad.invalid/sparql"), ("sparql", "DELETE WHERE {?s ?p ?o}"),
                           ("path", "/etc/passwd"), ("evidence", {"forged": True}),
                           ("capabilities", ["shell"]), ("state", "complete")):
            variants.append(json.dumps({"intent": base, key: value}))
        variants.extend([json.dumps({"intent": dict(base, view={"source": "other", "view": "public"})}),
                         json.dumps({"intent": dict(base, view={"source": "synthetic", "view": "private"})}),
                         json.dumps({"intent": dict(base, answer={"op": "aggregate"})}),
                         json.dumps({"intent": dict(base, arbitrary_file="/tmp/x")}),
                         "not json", json.dumps({"intent": {"version": "0.1"}})])
        runtime, provider = self.runtime(variants)
        with patch.object(Graph, "query", side_effect=AssertionError("Must not dispatch")):
            outcomes = [runtime.ask(DIRECT) for _ in variants]
        self.assertTrue(all(o["status"] == "invalid_proposal" for o in outcomes))
        self.assertEqual((provider.call_count, self.source.query_count), (len(variants), 0))
        self.assertFalse(self.root.exists())

    def test_curated_mapping_and_entity_resolution_cannot_be_invented(self):
        wrong = proposal(direct(), DIRECT)
        wrong["signatures"][1]["parameters"][0]["name"] = "reversed"
        unknown = proposal(direct(), DIRECT)
        unknown["answer"]["where"]["items"][1]["arguments"][1]["value"]["key"] = "impostor"
        narrowed = proposal(contextual(), DIRECT)
        runtime, provider = self.runtime([wrap(wrong), wrap(unknown), wrap(narrowed)])
        outcomes = [runtime.ask(DIRECT) for _ in range(3)]
        self.assertEqual([o["status"] for o in outcomes], ["invalid_proposal", "needs_user", "needs_user"])
        self.assertEqual((provider.call_count, self.source.query_count), (3, 0))

    def test_constant_answer_and_unstated_literal_do_not_dispatch(self):
        constant = proposal(direct(), DIRECT)
        constant["signatures"] = []
        constant["answer"] = {"op": "boolean", "origin": {"basis": "stated", "span": [0, len(DIRECT)]},
                              "where": {"op": "compare", "origin": {"basis": "stated", "span": [0, len(DIRECT)]},
                                        "operator": "eq", "left": {"op": "literal", "value": 1},
                                        "right": {"op": "literal", "value": 1}}}
        invented = proposal(direct(), DIRECT)
        invented["answer"]["where"]["items"].append({
            "op": "compare", "origin": {"basis": "stated", "span": [0, len(DIRECT)]},
            "operator": "eq", "left": {"op": "literal", "value": 999},
            "right": {"op": "literal", "value": 999}})
        runtime, provider = self.runtime([wrap(constant), wrap(invented)])
        outcomes = [runtime.ask(DIRECT), runtime.ask(DIRECT)]
        self.assertEqual([o["status"] for o in outcomes], ["needs_user", "needs_user"])
        self.assertEqual((provider.call_count, self.source.query_count), (2, 0))

    def test_model_failure_is_distinct_from_invalid_proposal(self):
        runtime, provider = self.runtime([])
        self.assertEqual(runtime.ask(DIRECT)["status"], "model_error")
        runtime, _ = self.runtime(["garbage"])
        self.assertEqual(runtime.ask(DIRECT)["status"], "invalid_proposal")
        self.assertEqual(self.source.query_count, 0)

    def test_artifact_expiry_and_name_confinement(self):
        runtime, _ = self.runtime([wrap(proposal(direct(), DIRECT))])
        run_id = runtime.ask(DIRECT)["run_id"]
        with self.assertRaises(ValueError):
            runtime.artifact(run_id, "../../evidence.sqlite")
        manifest_path = self.root / run_id / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "expired"):
            runtime.artifact(run_id, "answer.txt")
        self.assertTrue((self.root / run_id / "evidence.sqlite").exists())


class ProviderAndWebTests(unittest.TestCase):
    def test_real_adapter_parses_bounded_chat_response(self):
        class Response:
            status = 200
            headers = {}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size): return json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode()
        provider = OpenAICompatibleProvider("http://127.0.0.1:8080/v1", "local-model")
        with patch.object(provider._opener, "open", return_value=Response()) as call:
            self.assertEqual(provider.propose(({"role": "user", "content": "Hi"},)), "{}")
        sent = json.loads(call.call_args.args[0].data)
        self.assertEqual(sent["model"], "local-model")
        self.assertFalse(sent["stream"])
        self.assertEqual(provider.call_count, 1)
        with self.assertRaises(ValueError):
            OpenAICompatibleProvider("https://name:secret@example.invalid/v1", "model")

    def test_real_adapter_malformed_response_is_model_failure(self):
        class Response:
            status = 200
            headers = {}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size): return b'{"choices": []}'
        provider = OpenAICompatibleProvider("http://127.0.0.1:8080/v1", "local-model")
        with patch.object(provider._opener, "open", return_value=Response()):
            with self.assertRaises(ModelError):
                provider.propose(({"role": "user", "content": "Hi"},))

    def test_minimal_ask_ui_returns_state_and_download(self):
        with tempfile.TemporaryDirectory() as temp:
            source = LocalSource(VIEW, graph())
            provider = ScriptedProvider([wrap(proposal(direct(), DIRECT))])
            runtime = AskRuntime(source, provider, PROFILE, Path(temp))
            class FakeServer:
                def __init__(self, address, handler):
                    self.handler = handler

            with patch("ariadne.web.ThreadingHTTPServer", FakeServer):
                server = make_server(runtime, port=0)

            def invoke(method, path, body=b""):
                handler = object.__new__(server.handler)
                handler.path = path
                handler.headers = {"Content-Type": "application/json", "Content-Length": str(len(body))}
                handler.rfile = io.BytesIO(body)
                handler.wfile = io.BytesIO()
                handler.send_response = lambda status: setattr(handler, "status", status)
                handler.send_header = lambda *args: None
                handler.end_headers = lambda: None
                getattr(handler, method)()
                return handler.status, handler.wfile.getvalue()

            status, data = invoke("do_POST", "/api/ask", json.dumps({"question": DIRECT}).encode())
            self.assertEqual(status, 202)
            run_id = json.loads(data)["run_id"]
            for _ in range(100):
                _, data = invoke("do_GET", "/api/runs/" + run_id)
                state = json.loads(data)
                if state["result"]:
                    break
                time.sleep(0.02)
            self.assertEqual(state["state"], "Complete")
            self.assertEqual(state["result"]["status"], "complete")
            status, data = invoke("do_GET", "/api/runs/" + run_id + "/artifacts/query.rq")
            self.assertEqual(status, 200)
            self.assertIn(b"SELECT DISTINCT", data)
