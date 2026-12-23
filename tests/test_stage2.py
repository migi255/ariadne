import copy
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rdflib import BNode, Dataset, Graph, Literal as RDFLiteral, URIRef, XSD

from ariadne.evidence import EvidenceStore
from ariadne.ir import Boolean, Entity, Intent, Literal, Parameter, Signature, SourceView, parse_intent
from ariadne.sparql import Answer, GroundedPlan, LocalSource, RelationBinding
from examples import (ORIGIN, VIEW, all_of, compare, contextual, direct, entity, exists,
                      intent, project, relation, variable)
from grounding import NS, graph, grounded
from reference import atom, evaluate, load_fixture


def semantic_values(answer):
    if type(answer.values) is bool:
        return answer.values
    result = set()
    for row in answer.values:
        values = []
        for value in row:
            if isinstance(value, Entity):
                values.append(atom("entity", value.key, value.source))
            else:
                kind = {str: "string", int: "integer", bool: "boolean"}[type(value.value)]
                values.append(atom(kind, value.value, VIEW.source))
        result.add(tuple(values))
    return result


class Stage2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "evidence.sqlite"
        self.store = EvidenceStore(self.database)
        self.addCleanup(self.store.close)
        self.source = LocalSource(VIEW, graph())
        self.fixture = load_fixture()

    def run_intent(self, obj):
        expected = evaluate(obj, self.fixture)  # The original, independent Stage 1 oracle.
        request = self.source.prepare(grounded(obj))
        answer = self.source.execute(request, self.store)
        self.assertEqual(semantic_values(answer), expected)
        record = self.store.inspect(request.id)
        self.assertIsNotNone(record["raw_result"])
        self.assertEqual(record["answer"], answer.model_dump(mode="json"))
        self.assertEqual(record["request"]["sparql"], request.sparql)
        return request, answer

    def test_direct_contextual_population_and_typed_class(self):
        for obj in (direct(), contextual(),
                    intent(project(relation("glycan", member=variable("g"))), ("glycan",)),
                    intent(project(relation("explicit_type", subject=variable("g"),
                                            **{"class": entity("GlycanClass")})), ("explicit_type",))):
            with self.subTest(obj=obj.answer):
                self.run_intent(obj)
        self.assertEqual(self.source.query_count, 4)

    def test_named_roles_and_projection_order(self):
        obj = intent(project(relation("recorded_in", record=variable("r"), subject=variable("g")),
                             bindings=(("g", "entity"), ("r", "entity")), fields=("r", "g")),
                     ("recorded_in",))
        self.run_intent(obj)
        reversed_roles = intent(project(relation("organism", organism=variable("g"), subject=entity("human"))),
                                ("organism",))
        self.run_intent(reversed_roles)

    def test_distinct_projection_and_duplicate_witnesses(self):
        obj = intent(project(all_of(
            relation("recorded_in", subject=variable("g"), record=variable("r")),
            relation("record_organism", record=variable("r"), organism=entity("human")),
        ), bindings=(("g", "entity"), ("r", "entity"))), ("recorded_in", "record_organism"))
        request, answer = self.run_intent(obj)
        self.assertEqual(len(answer.values), 2)
        self.assertIn("SELECT DISTINCT", request.sparql)
        data = json.loads(obj.model_dump_json())
        data["answer"]["fields"] = ["g", "r"]
        _, answer = self.run_intent(parse_intent(json.dumps(data)))
        self.assertEqual(len(answer.values), 3)

    def test_every_comparison_operator(self):
        for op in ("eq", "ne", "lt", "le", "gt", "ge"):
            with self.subTest(op=op):
                self.run_intent(intent(project(all_of(
                    compare(op, variable("n"), Literal(value=130)),
                    relation("mass", subject=variable("g"), value=variable("n")),
                ), bindings=(("g", "entity"), ("n", "integer"))), ("mass",)))

    def test_literal_identity_in_results_and_retained_raw_evidence(self):
        for symbol, kind in (("mass", "integer"), ("reviewed", "boolean"), ("label", "string")):
            with self.subTest(kind=kind):
                role = "text" if kind == "string" else "value"
                obj = intent(project(relation(symbol, subject=variable("g"), **{role: variable("value")}),
                                     bindings=(("g", "entity"), ("value", kind)), fields=("value",)), (symbol,))
                request, answer = self.run_intent(obj)
                if kind != "string":
                    raw = json.loads(self.store.inspect(request.id)["raw_result"])
                    self.assertTrue(all(r[request.variables[0]]["datatype"] == str(getattr(XSD, kind))
                                        for r in raw["results"]["bindings"]))
                expected = {"integer": int, "boolean": bool, "string": str}[kind]
                self.assertTrue(all(type(row[0].value) is expected for row in answer.values))

    def test_boolean_and_integer_one_are_not_coerced(self):
        obj = intent(Boolean(origin=ORIGIN, where=compare("eq", Literal(value=True), Literal(value=1))), ())
        self.assert_prepare_denied(grounded(obj))
        for value in (True, 1, "1"):
            self.run_intent(intent(Boolean(origin=ORIGIN, where=compare(
                "eq", Literal(value=value), Literal(value=value))), ()))

    def test_string_escaping_cannot_introduce_sparql(self):
        text = '\" } SERVICE <https://bad.invalid> { ?s ?p ?o } #\n\\'
        obj = intent(Boolean(origin=ORIGIN, where=compare("eq", Literal(value=text), Literal(value=text))), ())
        self.run_intent(obj)

    def test_bound_string_literal_and_ambiguous_label_match_oracle(self):
        obj = intent(project(relation("label", subject=variable("g"), text=Literal(value="human"))), ("label",))
        _, answer = self.run_intent(obj)
        self.assertEqual(len(answer.values), 2)

    def test_plain_strings_are_refused_instead_of_silently_mismatching(self):
        self.assertNotEqual(RDFLiteral("human"), RDFLiteral("human", datatype=XSD.string))
        source_graph = graph()
        source_graph.add((URIRef(NS+"example"), URIRef(NS+"label"), RDFLiteral("human")))
        with patch.object(Graph, "query", side_effect=AssertionError("Must not dispatch")):
            with self.assertRaisesRegex(ValueError, "Unsupported datatype"):
                LocalSource(VIEW, source_graph)

    def test_boolean_existence_and_empty_result(self):
        for key in ("human", "absent"):
            self.run_intent(intent(Boolean(origin=ORIGIN, where=exists("g", relation(
                "organism", subject=variable("g"), organism=entity(key)
            ))), ("organism",)))
        obj = intent(project(relation("organism", subject=variable("g"), organism=entity("absent"))), ("organism",))
        self.run_intent(obj)

    def test_sibling_existentials_do_not_capture_each_other(self):
        self.run_intent(intent(Boolean(origin=ORIGIN, where=all_of(
            exists("g", relation("organism", subject=variable("g"), organism=entity("human"))),
            exists("g", relation("organism", subject=variable("g"), organism=entity("mouse"))),
        )), ("organism",)))

    def test_nested_existentials_can_bind_outer_projection_variable(self):
        obj = intent(project(exists("r", all_of(
            relation("recorded_in", subject=variable("g"), record=variable("r")),
            relation("record_organism", record=variable("r"), organism=entity("human")),
        ))), ("recorded_in", "record_organism"))
        self.run_intent(obj)

    def test_conjunction_reordering_and_renaming(self):
        data = json.loads(contextual().model_dump_json())
        data["answer"]["where"]["items"].reverse()
        self.run_intent(parse_intent(json.dumps(data)))
        original = self.source.prepare(grounded(contextual())).sparql
        text = contextual().model_dump_json().replace('"name":"g"', '"name":"different"').replace('"fields":["g"]', '"fields":["different"]')
        renamed = parse_intent(text)
        self.run_intent(renamed)
        self.assertEqual(self.source.prepare(grounded(renamed)).sparql, original)

    def test_nary_relation_mapping_uses_roles_not_positions(self):
        signature = Signature(name="association", parameters=tuple(Parameter(name=n, type="entity")
                                                                    for n in ("subject", "record", "organism")))
        obj = Intent(version="0.1", question=direct().question, view=VIEW, signatures=(signature,),
                     answer=project(relation("association", organism=entity("human"),
                                             record=variable("r"), subject=variable("g")),
                                    bindings=(("r", "entity"), ("g", "entity")), fields=("g", "r")))
        mapping = RelationBinding(signature=signature, triples=(("?subject", NS+"recordedIn", "?record"),
                                                               ("?record", NS+"recordOrganism", "?organism")))
        plan = grounded(direct()).model_copy(update={"intent": obj, "relations": (mapping,)})
        fixture = copy.deepcopy(self.fixture)
        fixture["relations"]["association"] = {"roles": ["subject", "record", "organism"],
            "types": ["entity"]*3, "rows": [["contextual", "r1", "human"], ["contextual", "r2", "human"], ["shared", "r3", "human"]]}
        answer = self.source.execute(self.source.prepare(plan), self.store)
        self.assertEqual(semantic_values(answer), evaluate(obj, fixture))

    def test_template_local_witnesses_are_fresh_per_occurrence(self):
        signature = Signature(name="recorded", parameters=(Parameter(name="subject", type="entity"),))
        obj = Intent(version="0.1", question=direct().question, view=VIEW, signatures=(signature,),
                     answer=Boolean(origin=ORIGIN, where=all_of(
                         relation("recorded", subject=entity("contextual")),
                         relation("recorded", subject=entity("shared")),
                     )))
        mapping = RelationBinding(signature=signature, triples=(("?subject", NS+"recordedIn", "?hidden"),))
        plan = grounded(direct()).model_copy(update={"intent": obj, "relations": (mapping,)})
        fixture = copy.deepcopy(self.fixture)
        fixture["relations"]["recorded"] = {"roles": ["subject"], "types": ["entity"],
                                              "rows": [["contextual"], ["shared"]]}
        answer = self.source.execute(self.source.prepare(plan), self.store)
        self.assertEqual(semantic_values(answer), evaluate(obj, fixture))

    def assert_prepare_denied(self, plan):
        before = self.source.query_count
        with patch.object(Graph, "query", side_effect=AssertionError("Must not dispatch")):
            with self.assertRaises(ValueError):
                self.source.prepare(plan)
        self.assertEqual(self.source.query_count, before)

    def test_unavailable_source_and_view_dispatch_zero_queries(self):
        for view in (SourceView(source="other", view="public"), SourceView(source="synthetic", view="private")):
            plan = grounded(direct())
            self.assert_prepare_denied(plan.model_copy(update={"intent": plan.intent.model_copy(update={"view": view})}))

    def test_invalid_semantics_and_roles_dispatch_zero_queries(self):
        plan = grounded(direct())
        for change in ("type", "scope", "role"):
            with self.subTest(change=change):
                data = json.loads(plan.model_dump_json())
                if change == "type":
                    data["intent"]["answer"]["bindings"][0]["type"] = "integer"
                elif change == "scope":
                    data["intent"]["answer"]["fields"] = ["unbound"]
                else:
                    data["intent"]["answer"]["where"]["items"][0]["arguments"][0]["name"] = "wrong"
                self.assert_prepare_denied(GroundedPlan.model_validate_json(json.dumps(data)))

    def test_missing_mapping_entity_or_role_dispatch_zero_queries(self):
        plan = grounded(direct())
        self.assert_prepare_denied(plan.model_copy(update={"relations": plan.relations[:1]}))
        self.assert_prepare_denied(plan.model_copy(update={"entities": ()}))
        binding = plan.relations[0].model_copy(update={"triples": ((NS+"direct", NS+"memberOf", NS+"GlycanPopulation"),)})
        self.assert_prepare_denied(plan.model_copy(update={"relations": (binding, plan.relations[1])}))

    def test_ambiguous_entity_mapping_and_bad_signature_rejected(self):
        plan = grounded(direct())
        self.assert_prepare_denied(plan.model_copy(update={"entities": plan.entities + (("alias", NS+"human"),)}))
        signature = plan.relations[0].signature.model_copy(update={"parameters": (Parameter(name="member", type="integer"),)})
        bad = plan.relations[0].model_copy(update={"signature": signature})
        self.assert_prepare_denied(plan.model_copy(update={"relations": (bad, plan.relations[1])}))

    def test_scalar_subject_and_empty_manual_basis_rejected(self):
        obj = intent(project(relation("label", subject=variable("g"), text=Literal(value="human"))), ("label",))
        plan = grounded(obj)
        bad = plan.relations[0].model_copy(update={"triples": (("?text", NS+"label", "?subject"),)})
        self.assert_prepare_denied(plan.model_copy(update={"relations": (bad,)}))
        self.assert_prepare_denied(plan.model_copy(update={"basis": "  "}))

    def test_query_injection_in_mapping_is_rejected(self):
        plan = grounded(direct())
        for text in ('urn:bad> . SERVICE <https://bad.invalid>', '?bad }', 'relative', 'urn:a\n'):
            binding = plan.relations[0].model_copy(update={"triples": (("?member", text, NS+"GlycanPopulation"),)})
            self.assert_prepare_denied(plan.model_copy(update={"relations": (binding, plan.relations[1])}))

    def test_deferred_operators_cannot_enter_preparation(self):
        data = json.loads(grounded(direct()).model_dump_json())
        for op in ("aggregate", "not_exists", "any", "call", "sparql"):
            data["intent"]["answer"]["where"] = {"op": op}
            with self.subTest(op=op), self.assertRaises(ValueError):
                GroundedPlan.model_validate_json(json.dumps(data))
        self.assertEqual(self.source.query_count, 0)

    def test_tampered_request_plan_scope_hash_variables_and_query_rejected(self):
        request = self.source.prepare(grounded(direct()))
        changes = ({"sparql": "ASK {}"}, {"source_sha256": "0"*64}, {"variables": ("wrong",)},
                   {"id": "unknown"}, {"plan": grounded(contextual())})
        for update in changes:
            with self.subTest(update=update), patch.object(Graph, "query", side_effect=AssertionError("Must not dispatch")):
                with self.assertRaisesRegex(ValueError, "tampered"):
                    self.source.execute(request.model_copy(update=update), self.store)
        self.assertEqual(self.source.query_count, 0)
        self.source.execute(request, self.store)
        with self.assertRaises(ValueError):
            self.source.execute(request, self.store)
        self.assertEqual(self.source.query_count, 1)

    def test_source_changes_after_prepare_are_rejected(self):
        request = self.source.prepare(grounded(direct()))
        self.source._graph.add((URIRef(NS+"new"), URIRef(NS+"p"), URIRef(NS+"o")))
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.source.execute(request, self.store)
        self.assertEqual(self.source.query_count, 0)

    def test_input_graph_is_copied_and_requests_cannot_move_between_views(self):
        original = graph()
        source = LocalSource(VIEW, original)
        request = source.prepare(grounded(direct()))
        original.remove((None, None, None))
        answer = source.execute(request, self.store)
        self.assertEqual(semantic_values(answer), evaluate(direct(), self.fixture))
        with self.assertRaises(ValueError):
            self.source.execute(request, self.store)
        self.assertEqual(self.source.query_count, 0)

    def test_noncanonical_and_unsupported_rdf_terms_rejected_before_queries(self):
        for term in (RDFLiteral("01", datatype=XSD.integer, normalize=False),
                     RDFLiteral("1", datatype=XSD.boolean, normalize=False),
                     RDFLiteral("1", datatype=XSD.int, normalize=False),
                     RDFLiteral("word", lang="en"), BNode("local")):
            with self.subTest(term=term):
                source_graph = graph()
                source_graph.add((URIRef(NS+"s"), URIRef(NS+"p"), term))
                with self.assertRaises(ValueError):
                    LocalSource(VIEW, source_graph)
        with self.assertRaises(ValueError):
            LocalSource(VIEW, Dataset())

    def fake_response(self, request, data):
        class Result:
            def serialize(self, format):
                return json.dumps(data).encode()
        with patch.object(Graph, "query", return_value=Result()):
            with self.assertRaises(ValueError):
                self.source.execute(request, self.store)
        record = self.store.inspect(request.id)
        self.assertIsNone(record["answer"])
        self.assertIsNotNone(record["error"])
        self.assertIsNotNone(record["raw_result"])

    def test_invalid_result_shapes_never_produce_answers(self):
        for data in (None, {}, {"head": {"vars": ["wrong"]}, "results": {"bindings": []}}):
            with self.subTest(data=data):
                self.fake_response(self.source.prepare(grounded(direct())), data)

    def test_missing_unknown_duplicate_or_ill_typed_result_cells(self):
        for cells in ([{}], [{"type": "bnode", "value": "x"}], [{"type": "uri", "value": NS+"not_registered"}],
                      [{"type": "uri", "value": NS+"direct", "extra": "bad"}],
                      [{"type": "uri", "value": NS+"direct"}]*2):
            request = self.source.prepare(grounded(direct()))
            rows = [{request.variables[0]: c} if c else {} for c in cells]
            self.fake_response(request, {"head": {"vars": list(request.variables)}, "results": {"bindings": rows}})

    def test_result_datatype_and_lexical_errors_fail_closed(self):
        obj = intent(project(relation("mass", subject=variable("g"), value=variable("n")),
                             bindings=(("g", "entity"), ("n", "integer")), fields=("n",)), ("mass",))
        for datatype, value in ((str(XSD.boolean), "true"), (str(XSD.integer), "01"), (str(XSD.integer), "bad")):
            request = self.source.prepare(grounded(obj))
            self.fake_response(request, {"head": {"vars": list(request.variables)}, "results": {"bindings": [
                {request.variables[0]: {"type": "literal", "datatype": datatype, "value": value}}
            ]}})

    def test_ask_requires_exact_boolean(self):
        obj = intent(Boolean(origin=ORIGIN, where=compare("eq", Literal(value=1), Literal(value=1))), ())
        for value in (1, "true", None):
            self.fake_response(self.source.prepare(grounded(obj)), {"head": {}, "boolean": value})

    def test_row_limit_never_silently_truncates_distinct_answer(self):
        source = LocalSource(VIEW, graph(), max_rows=1)
        request = source.prepare(grounded(direct()))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            source.execute(request, self.store)
        self.assertIsNone(self.store.inspect(request.id)["answer"])
        source = LocalSource(VIEW, graph(), max_rows=2)
        answer = source.execute(source.prepare(grounded(direct())), self.store)
        self.assertEqual(len(answer.values), 2)

    def test_admission_storage_failure_dispatches_zero_queries(self):
        request = self.source.prepare(grounded(direct()))
        with patch.object(self.store, "_begin", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.source.execute(request, self.store)
        self.assertEqual(self.source.query_count, 0)

    def test_commit_failure_returns_no_answer(self):
        request = self.source.prepare(grounded(direct()))
        with patch.object(self.store, "_finish", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.source.execute(request, self.store)
        self.assertIsNone(self.store.inspect(request.id)["answer"])
        with self.assertRaises(ValueError):
            self.source.execute(request, self.store)

    def test_retention_survives_reopen_and_exports_without_execution(self):
        request, answer = self.run_intent(contextual())
        reopened = EvidenceStore(self.database)
        try:
            document = reopened.export(request.id)
            self.assertEqual(document, self.store.export(request.id))
            record = json.loads(document)
            self.assertEqual(Answer.model_validate_json(json.dumps(record["answer"])), answer)
            self.assertEqual(len(record["source"]), 28)
            self.assertEqual(record["request"]["plan"]["basis"], request.plan.basis)
            self.assertEqual(self.source.query_count, 1)
        finally:
            reopened.close()

    def test_inspect_and_export_cli(self):
        request, _ = self.run_intent(direct())
        for command in ("inspect", "export"):
            result = subprocess.run([sys.executable, "-m", "ariadne", command, str(self.database), request.id],
                                    check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout), self.store.inspect(request.id))

    def test_read_only_inspection_never_creates_or_updates_evidence(self):
        absent = Path(self.temp.name) / "not-created.sqlite"
        with self.assertRaises(sqlite3.OperationalError):
            EvidenceStore(absent, read_only=True)
        self.assertFalse(absent.exists())
        request, _ = self.run_intent(direct())
        read_only = EvidenceStore(self.database, read_only=True)
        try:
            self.assertEqual(read_only.inspect(request.id), self.store.inspect(request.id))
            pending = self.source.prepare(grounded(contextual()))
            with self.assertRaises(sqlite3.OperationalError):
                self.source.execute(pending, read_only)
            self.assertEqual(self.source.query_count, 1)
        finally:
            read_only.close()

    def test_checksum_tampering_is_detected(self):
        request, _ = self.run_intent(direct())
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE receipts SET document='{}' WHERE id=?", (request.id,))
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.store.inspect(request.id)

    def test_interrupted_admission_is_inspectable_not_replayed(self):
        request = self.source.prepare(grounded(direct()))
        self.store._begin(request, self.source._snapshot)
        record = self.store.inspect(request.id)
        self.assertIsNone(record["raw_result"])
        self.assertIsNone(record["answer"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.source.execute(request, self.store)
        self.assertEqual(self.source.query_count, 0)

    def test_replay_from_retained_snapshot_and_plan(self):
        request, answer = self.run_intent(direct())
        record = self.store.inspect(request.id)
        restored_graph = Graph()
        for triple in record["source"]:
            terms = []
            for cell in triple:
                terms.append(URIRef(cell["value"]) if cell["type"] == "uri" else RDFLiteral(
                    cell["value"], datatype=URIRef(cell["datatype"]) if "datatype" in cell else None, normalize=False))
            restored_graph.add(tuple(terms))
        source = LocalSource(VIEW, restored_graph)
        plan = GroundedPlan.model_validate_json(json.dumps(record["request"]["plan"]))
        prepared = source.prepare(plan)
        self.assertEqual(prepared.sparql, request.sparql)
        replay = source.execute(prepared, self.store)
        self.assertEqual(replay.values, answer.values)
        self.assertNotEqual(replay.evidence, answer.evidence)
