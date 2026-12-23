"""Live-failure regressions with authored proposals and mocked HTTP responses."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ariadne import documents
from ariadne.ask import AskRuntime
from ariadne.provider import OpenAICompatibleProvider
from ariadne.sparql import LocalSource
from examples import VIEW, direct
from grounding import graph
from test_stage3 import DIRECT, PROFILE, proposal, wrap
from test_stage5 import CapturingProvider


DOCUMENT_QUESTION = "What are the different possible interpretations of human-associated glycans described in our GlyCosmos extraction notes?"


class Response:
    status = 200
    headers = {}

    def __init__(self, choice): self.raw = json.dumps({"choices": [choice]}).encode()
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, size): return self.raw[:size]


class AskFailureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = LocalSource(VIEW, graph())

    def runtime(self, responses):
        provider = CapturingProvider(responses)
        return AskRuntime(self.source, provider, PROFILE, self.base / "asks"), provider

    def reference(self, runtime):
        store = runtime.document_store()
        try:
            item = documents.register(store, documents.Contribution(
                title="GlyCosmos extraction notes", kind="note", contributor="Researcher A",
                content="Human-associated glycans may mean direct annotation or association through a record.",
                view=VIEW, provenance="Synthetic notes for the live-question regression"))
            return documents.Reference(resource_id=item.id, digest=item.digest, version=item.version)
        finally:
            store.close()

    def assert_not_executed(self, runtime):
        self.assertEqual(self.source.query_count, 0)
        self.assertFalse(runtime.root.exists())

    def test_contract_describes_discriminators_parameters_and_capability_envelopes(self):
        runtime, _ = self.runtime([])
        system = runtime._messages(DOCUMENT_QUESTION)[0]["content"]
        self.assertIn("explicit 'op' discriminator", system)
        self.assertIn("contain at least one parameter", system)
        for op in ("project", "boolean", "rel", "all", "exists", "compare", "var", "entity", "literal"):
            self.assertIn("op:'" + op + "'", system)
        self.assertIn('{"unsupported": "document_analysis"}', system)
        self.assertIn('{"unsupported": "operation"}', system)
        self.assertIn("attaching a document supplies grounding context", system.casefold())

    def test_document_synthesis_with_exact_reference_is_unsupported_without_query(self):
        runtime, provider = self.runtime(['{"unsupported":"document_analysis"}'])
        reference = self.reference(runtime)
        states = []
        result = runtime.ask(DOCUMENT_QUESTION, document_references=(reference,), on_state=states.append)
        self.assertEqual((result["status"], result["reason"]), ("unsupported", "document_analysis"))
        self.assertIn("not supported yet", result["message"])
        self.assertEqual(provider.call_count, 1)
        self.assertEqual(states, ["Retrieving context", "Interpreting", "Validating", "Unsupported"])
        self.assertEqual(result["configured_context"][0]["resource_id"], reference.resource_id)
        self.assertEqual(result["configured_context"][0]["digest"], reference.digest)
        self.assertIn("untrusted data", provider.messages[-1]["content"])
        self.assert_not_executed(runtime)

    def test_document_context_still_supports_known_graph_fast_path(self):
        runtime, provider = self.runtime([wrap(proposal(direct(), DIRECT))])
        reference = self.reference(runtime)
        result = runtime.ask(DIRECT, document_references=(reference,))
        self.assertEqual(result["status"], "complete")
        self.assertEqual((provider.call_count, self.source.query_count), (1, 1))
        self.assertIn("query.rq", result["files"])
        self.assertIn("evidence", result["answer"])
        self.assertEqual(result["configured_context"][0]["resource_id"], reference.resource_id)

    def test_other_unsupported_operation_has_runtime_owned_message(self):
        runtime, _ = self.runtime(['{"unsupported":"operation"}'])
        result = runtime.ask("Count and rank all glycans.")
        self.assertEqual((result["status"], result["reason"]), ("unsupported", "operation"))
        self.assertIn("answer shape", result["message"])
        self.assert_not_executed(runtime)

    def test_unsupported_envelope_rejects_unknown_reasons_types_and_authority_fields(self):
        responses = [json.dumps(value) for value in (
            {"unsupported": "secret-model-text"}, {"unsupported": None}, {"unsupported": []},
            {"unsupported": {"reason": "document_analysis"}},
            {"unsupported": "document_analysis", "endpoint": "https://bad.invalid"},
            {"unsupported": "document_analysis", "needs_user": "Proceed?"},
            {"unsupported": "document_analysis", "intent": proposal(direct(), DIRECT)})]
        runtime, provider = self.runtime(responses)
        for _ in responses:
            result = runtime.ask(DOCUMENT_QUESTION)
            self.assertEqual(result["status"], "invalid_proposal")
            self.assertNotIn("secret-model-text", json.dumps(result))
        self.assertEqual(provider.call_count, len(responses))
        self.assert_not_executed(runtime)

    def test_reported_schema_failures_are_concise_and_never_repaired(self):
        data = proposal(direct(), DOCUMENT_QUESTION)
        data["signatures"][0]["parameters"] = []
        del data["answer"]["op"]
        runtime, provider = self.runtime([wrap(data)])
        reference = self.reference(runtime)
        result = runtime.ask(DOCUMENT_QUESTION, document_references=(reference,))
        self.assertEqual(result["status"], "invalid_proposal")
        self.assertEqual(result["diagnostics"], [
            {"path": "signatures.0.parameters", "code": "too_short"},
            {"path": "answer", "code": "union_tag_not_found"}])
        self.assertIn("at least one item", result["message"])
        self.assertIn("'op' discriminator", result["message"])
        self.assertIn("No SPARQL was executed", result["message"])
        for detail in ("input_value", "input_type", "errors.pydantic", "validation errors for"):
            self.assertNotIn(detail, json.dumps(result))
        self.assertEqual(provider.call_count, 1)
        self.assert_not_executed(runtime)

    def test_diagnostics_do_not_echo_unknown_field_names_or_input_values(self):
        marker = "PRIVATE-DOCUMENT-CONTENT-DO-NOT-PERSIST"
        data = proposal(direct(), DIRECT)
        data[marker] = marker
        data["answer"]["op"] = marker
        runtime, _ = self.runtime([wrap(data)])
        reference = self.reference(runtime)
        result = runtime.ask(DIRECT, document_references=(reference,))
        self.assertEqual(result["status"], "invalid_proposal")
        self.assertNotIn(marker, json.dumps(result))
        self.assertIn("[unknown field]", json.dumps(result["diagnostics"]))
        self.assertNotIn(marker.encode(), runtime.knowledge_path.read_bytes())
        self.assert_not_executed(runtime)

    def test_short_origin_span_does_not_misreport_a_nonempty_array_rule(self):
        data = proposal(direct(), DIRECT)
        data["answer"]["origin"]["span"] = [0]
        runtime, _ = self.runtime([wrap(data)])
        result = runtime.ask(DIRECT)
        self.assertEqual(result["status"], "invalid_proposal")
        self.assertIn("origin.span.1: is required", result["message"])
        self.assertNotIn("at least one item", result["message"])
        self.assert_not_executed(runtime)

    def test_malformed_json_is_invalid_proposal_without_retry_or_json_repair(self):
        valid = wrap(proposal(direct(), DIRECT))
        responses = [valid[:-1], "```json\n" + valid + "\n```", valid + " trailing text", "[]"]
        runtime, provider = self.runtime(responses)
        for index in range(len(responses)):
            result = runtime.ask(DIRECT)
            self.assertEqual(result["status"], "invalid_proposal")
            if index < 3:
                self.assertEqual(result["diagnostics"][0]["code"], "invalid_json")
        self.assertEqual(provider.call_count, len(responses))
        self.assert_not_executed(runtime)

    def test_truncation_is_distinct_even_with_valid_json_or_no_content(self):
        runtime, _ = self.runtime([])
        provider = OpenAICompatibleProvider("http://127.0.0.1:8080/v1", "gpt-oss-20b")
        runtime.provider = provider
        for content in (wrap(proposal(direct(), DIRECT)), '{"intent":', None):
            with self.subTest(content=content), patch.object(provider._opener, "open", return_value=Response(
                    {"finish_reason": "length", "message": {"content": content}})):
                result = runtime.ask(DIRECT)
            self.assertEqual((result["status"], result["category"]), ("model_error", "model_truncated"))
            self.assertIn("token limit", result["message"])
        self.assertEqual(provider.call_count, 3)
        self.assert_not_executed(runtime)

    def test_normal_adapter_completion_preserves_text_and_request_configuration(self):
        for finish in ("stop", None):
            with self.subTest(finish=finish):
                runtime, _ = self.runtime([])
                provider = OpenAICompatibleProvider("http://127.0.0.1:8080/v1", "gpt-oss-20b", max_tokens=1536)
                runtime.provider = provider
                choice = {"message": {"content": wrap(proposal(direct(), DIRECT))}}
                if finish is not None:
                    choice["finish_reason"] = finish
                with patch.object(provider._opener, "open", return_value=Response(choice)) as call:
                    result = runtime.ask(DIRECT)
                self.assertEqual(result["status"], "complete")
                sent = json.loads(call.call_args.args[0].data)
                self.assertEqual((sent["model"], sent["max_tokens"], sent["stream"]), ("gpt-oss-20b", 1536, False))
                self.assertNotIn("response_format", sent)
        self.assertEqual(self.source.query_count, 2)

    def test_completed_malformed_output_remains_invalid_not_truncated(self):
        runtime, _ = self.runtime([])
        provider = OpenAICompatibleProvider("http://127.0.0.1:8080/v1", "gpt-oss-20b")
        runtime.provider = provider
        with patch.object(provider._opener, "open", return_value=Response(
                {"finish_reason": "stop", "message": {"content": '{"intent":'}})):
            result = runtime.ask(DIRECT)
        self.assertEqual(result["status"], "invalid_proposal")
        self.assertEqual(result["diagnostics"][0]["code"], "invalid_json")
        self.assert_not_executed(runtime)

    def test_malformed_provider_choice_remains_protocol_error(self):
        runtime, _ = self.runtime([])
        provider = OpenAICompatibleProvider("http://127.0.0.1:8080/v1", "gpt-oss-20b")
        runtime.provider = provider
        with patch.object(provider._opener, "open", return_value=Response("not a choice object")):
            result = runtime.ask(DIRECT)
        self.assertEqual((result["status"], result["category"]), ("model_error", "model_protocol"))
        self.assert_not_executed(runtime)
