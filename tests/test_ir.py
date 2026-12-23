import copy
import json
import unittest

from ariadne.ir import (
    All, Boolean, Entity, EvidenceRef, Intent, Literal, Origin, Parameter, Project,
    Signature, SourceView, parse_intent, validate_intent,
)
from examples import (
    ORIGIN, VIEW, all_of, compare, contextual, direct, entity, exists, intent,
    project, relation, variable,
)
from reference import atom, evaluate, load_fixture


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(direct().model_dump_json())

    def parse(self, data):
        return parse_intent(json.dumps(data))

    def reject(self, data):
        with self.assertRaises(ValueError):
            self.parse(data)

    def test_json_round_trip_preserves_typed_ir_and_requirements(self):
        original = contextual()
        parsed = parse_intent(original.model_dump_json())
        self.assertEqual(original, parsed)
        self.assertEqual(validate_intent(original), validate_intent(parsed))
        self.assertEqual(Intent.model_json_schema()["title"], "Intent")

    def test_version_required_and_unknown_version_rejected(self):
        for version in (None, "0.2", 1):
            with self.subTest(version=version):
                data = copy.deepcopy(self.data)
                if version is None:
                    del data["version"]
                else:
                    data["version"] = version
                self.reject(data)

    def test_unknown_fields_rejected_at_every_boundary(self):
        for path in ((), ("view",), ("answer",), ("answer", "where"), ("signatures", 0)):
            with self.subTest(path=path):
                data = copy.deepcopy(self.data)
                node = data
                for part in path:
                    node = node[part]
                node["endpoint"] = "https://unregistered.invalid"
                self.reject(data)

    def test_deferred_operators_have_no_accepted_representation(self):
        for op in ("any", "not_exists", "forall", "aggregate", "optional", "lambda", "sparql", "call"):
            with self.subTest(op=op):
                data = copy.deepcopy(self.data)
                data["answer"]["where"] = {"op": op}
                self.reject(data)
        self.data["answer"]["op"] = "aggregate"
        self.reject(self.data)

    def test_no_answer_order_limit_or_duplicate_mode_yet(self):
        for field, value in (("limit", 10), ("order", "g"), ("distinct", False)):
            with self.subTest(field=field):
                data = copy.deepcopy(self.data)
                data["answer"][field] = value
                self.reject(data)

    def test_unknown_and_duplicate_signatures_rejected(self):
        self.data["signatures"].pop()
        self.reject(self.data)
        self.data = json.loads(direct().model_dump_json())
        self.data["signatures"].append(self.data["signatures"][0])
        self.reject(self.data)

    def test_unused_signature_rejected(self):
        self.data["signatures"].append({"name": "unused", "parameters": [{"name": "x", "type": "entity"}]})
        self.reject(self.data)

    def test_fixed_arity_and_named_roles(self):
        arguments = self.data["answer"]["where"]["items"][1]["arguments"]
        arguments.pop()
        self.reject(self.data)
        self.data = json.loads(direct().model_dump_json())
        self.data["answer"]["where"]["items"][1]["arguments"][1]["name"] = "wrong_role"
        self.reject(self.data)

    def test_duplicate_parameters_arguments_and_bindings(self):
        for path in (("signatures", 0, "parameters"), ("answer", "bindings"),
                     ("answer", "where", "items", 0, "arguments")):
            with self.subTest(path=path):
                data = copy.deepcopy(self.data)
                node = data
                for part in path:
                    node = node[part]
                node.append(node[0])
                self.reject(data)

    def test_empty_required_collections_rejected(self):
        for path in (("answer", "fields"), ("answer", "bindings"),
                     ("answer", "where", "items"), ("signatures", 0, "parameters")):
            with self.subTest(path=path):
                data = copy.deepcopy(self.data)
                node = data
                for part in path[:-1]:
                    node = node[part]
                node[path[-1]] = []
                self.reject(data)

    def test_unbound_variable_rejected(self):
        self.data["answer"]["where"]["items"][0]["arguments"][0]["value"]["name"] = "unknown"
        self.reject(self.data)

    def test_type_mismatch_rejected(self):
        self.data["answer"]["bindings"][0]["type"] = "integer"
        self.reject(self.data)

    def test_unsupported_primitive_types_rejected(self):
        for kind in ("decimal", "datetime", "source_term", "anything"):
            with self.subTest(kind=kind):
                data = copy.deepcopy(self.data)
                data["answer"]["bindings"][0]["type"] = kind
                self.reject(data)

    def test_source_scoped_entity_and_view_reference(self):
        self.data["answer"]["where"]["items"][1]["arguments"][1]["value"]["source"] = "other"
        self.reject(self.data)
        a = EvidenceRef(view=VIEW, key="same")
        b = EvidenceRef(view=SourceView(source="synthetic", view="private"), key="same")
        c = EvidenceRef(view=SourceView(source="other", view="public"), key="same")
        self.assertEqual(len({a, b, c}), 3)
        with self.assertRaises(ValueError):
            EvidenceRef(view=VIEW, key="")

    def test_view_mismatch_cannot_be_evaluated_against_wrong_fixture(self):
        self.data["view"]["view"] = "private"
        with self.assertRaisesRegex(ValueError, "view mismatch"):
            evaluate(self.parse(self.data), load_fixture())

    def test_existential_variable_cannot_escape(self):
        obj = contextual()
        data = json.loads(obj.model_dump_json())
        data["answer"]["fields"] = ["record"]
        self.reject(data)
        data = json.loads(obj.model_dump_json())
        data["answer"]["where"]["items"].append({
            "op": "rel", "origin": ORIGIN.model_dump(mode="json"), "symbol": "glycan",
            "arguments": [{"name": "member", "value": {"op": "var", "name": "record"}}],
        })
        self.reject(data)

    def test_variable_shadowing_rejected(self):
        data = json.loads(contextual().model_dump_json())
        data["answer"]["where"]["items"][1]["bindings"][0]["name"] = "g"
        self.reject(data)

    def test_comparisons_cannot_create_finite_bindings(self):
        candidate = intent(project(compare("eq", variable("g"), entity("human"))), ())
        with self.assertRaisesRegex(ValueError, "positive relation"):
            validate_intent(candidate)
        candidate = intent(Boolean(origin=ORIGIN, where=exists(
            "g", compare("eq", variable("g"), entity("human"))
        )), ())
        with self.assertRaisesRegex(ValueError, "positive relation"):
            validate_intent(candidate)

    def test_projection_cannot_repeat_fields(self):
        self.data["answer"]["fields"] = ["g", "g"]
        self.reject(self.data)

    def test_literal_types_are_not_coerced(self):
        for value in (1.0, None, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Literal(value=value)
        for value in (1, True, "1"):
            self.assertIs(type(Literal(value=value).value), type(value))
        self.assertIs(type(Literal.model_validate_json('{"value": true}').value), bool)

    def test_literal_equality_and_hash_preserve_type(self):
        self.assertEqual(len({Literal(value=True), Literal(value=1), Literal(value="1")}), 3)
        self.assertEqual(Literal(value=1), Literal(value=1))
        self.assertNotEqual(compare("eq", Literal(value=True), Literal(value=True)),
                            compare("eq", Literal(value=1), Literal(value=1)))

    def test_comparison_types_must_match_and_order_is_integer_only(self):
        for op, left, right in (("eq", Literal(value=True), Literal(value=1)),
                                ("lt", Literal(value="a"), Literal(value="b")),
                                ("gt", entity("a"), entity("b")),
                                ("eq", Literal(value="1"), Literal(value=1))):
            with self.subTest(op=op, left=left):
                obj = intent(Boolean(origin=ORIGIN, where=compare(op, left, right)), ())
                with self.assertRaises(ValueError):
                    validate_intent(obj)

    def test_provenance_required_and_spans_validated(self):
        for span in ((-1, 4), (4, 4), (0, 1000), (True, 4)):
            with self.subTest(span=span):
                data = copy.deepcopy(self.data)
                data["answer"]["where"]["origin"]["span"] = span
                self.reject(data)
        del self.data["answer"]["origin"]
        self.reject(self.data)

    def test_inference_and_symbols_stay_unresolved(self):
        self.data["answer"]["where"]["items"][1]["origin"]["basis"] = "inferred"
        requirements = validate_intent(self.parse(self.data))
        self.assertEqual([r.kind for r in requirements].count("relation_binding"), 2)
        self.assertEqual([r.kind for r in requirements].count("entity_identity"), 1)
        self.assertEqual([r.target for r in requirements if r.kind == "interpretation"],
                         ["answer.where.items[1]"])
        self.assertTrue(all(set(r.model_dump()) == {"kind", "target"} for r in requirements))

    def test_records_and_nested_collections_are_immutable(self):
        obj = direct()
        with self.assertRaises(ValueError):
            obj.view.source = "other"
        with self.assertRaises(ValueError):
            obj.answer.where.items[0].symbol = "other"
        self.assertIsInstance(obj.answer.bindings, tuple)
        self.assertIsInstance(obj.answer.where.items, tuple)


class SemanticsTests(unittest.TestCase):
    def setUp(self):
        self.graph = load_fixture()

    def keys(self, result):
        return {row[0][-1] for row in result}

    def test_population_is_not_inferred_from_explicit_type_or_ontology(self):
        population = intent(project(relation("glycan", member=variable("g"))), ("glycan",))
        self.assertEqual(self.keys(evaluate(population, self.graph)),
                         {"direct", "contextual", "shared", "untyped", "misleading"})
        typed = intent(project(relation("explicit_type", subject=variable("g"),
                                        **{"class": entity("GlycanClass")})), ("explicit_type",))
        self.assertNotIn("untyped", self.keys(evaluate(typed, self.graph)))
        self.graph["ontology_notes"] = "A different unsupported claim"
        self.assertIn("untyped", self.keys(evaluate(population, self.graph)))

    def test_direct_and_contextual_relations_are_distinct(self):
        self.assertEqual(self.keys(evaluate(direct(), self.graph)), {"direct", "untyped"})
        self.assertEqual(self.keys(evaluate(contextual(), self.graph)), {"contextual", "shared"})

    def test_counterexample_graph_prevents_identifier_based_shortcuts(self):
        graph = load_fixture("counterexample")
        self.assertEqual(self.keys(evaluate(direct(), graph)), {"contextual"})
        self.assertEqual(self.keys(evaluate(contextual(), graph)), {"direct"})

    def test_ambiguous_label_does_not_resolve_identity(self):
        labelled = intent(project(relation("label", subject=variable("g"), text=Literal(value="human"))),
                          ("label",))
        self.assertEqual(self.keys(evaluate(labelled, self.graph)), {"human", "impostor"})
        self.assertNotIn("misleading", self.keys(evaluate(direct(), self.graph)))

    def test_duplicate_witnesses_do_not_duplicate_projection(self):
        self.assertEqual(len(evaluate(contextual(), self.graph)), 2)
        self.graph["relations"]["recorded_in"]["rows"].append(["contextual", "r4"])
        self.graph["relations"]["record_organism"]["rows"].append(["r4", "human"])
        self.graph["relations"]["glycan"]["rows"].append(["contextual"])
        self.assertEqual(len(evaluate(contextual(), self.graph)), 2)

    def test_projection_discards_unprojected_witnesses(self):
        obj = intent(project(all_of(
            relation("recorded_in", subject=variable("g"), record=variable("r")),
            relation("record_organism", record=variable("r"), organism=entity("human")),
        ), bindings=(("g", "entity"), ("r", "entity"))), ("recorded_in", "record_organism"))
        self.assertEqual(evaluate(obj, self.graph), evaluate(contextual(), self.graph))
        data = json.loads(obj.model_dump_json())
        data["answer"]["fields"] = ["g", "r"]
        self.assertEqual(len(evaluate(parse_intent(json.dumps(data)), self.graph)), 3)

    def test_conjunction_is_order_independent_and_preserves_shared_binding(self):
        data = json.loads(direct().model_dump_json())
        data["answer"]["where"]["items"].reverse()
        self.assertEqual(evaluate(parse_intent(json.dumps(data)), self.graph), evaluate(direct(), self.graph))
        only_glycan = intent(project(all_of(
            relation("glycan", member=variable("g")),
            relation("label", subject=variable("g"), text=Literal(value="human")),
        )), ("glycan", "label"))
        self.assertEqual(evaluate(only_glycan, self.graph), set())

    def test_named_argument_order_is_irrelevant_but_role_direction_is_not(self):
        data = json.loads(direct().model_dump_json())
        args = data["answer"]["where"]["items"][1]["arguments"]
        args.reverse()
        self.assertEqual(evaluate(parse_intent(json.dumps(data)), self.graph), evaluate(direct(), self.graph))
        args[0]["value"], args[1]["value"] = args[1]["value"], args[0]["value"]
        self.assertEqual(evaluate(parse_intent(json.dumps(data)), self.graph), set())

    def test_integer_comparisons_have_distinct_boundary_meanings(self):
        expected = {"eq": {"contextual"}, "ne": {"direct", "shared", "untyped"},
                    "lt": {"direct", "untyped"}, "le": {"direct", "untyped", "contextual"},
                    "gt": {"shared"}, "ge": {"contextual", "shared"}}
        for op, names in expected.items():
            with self.subTest(op=op):
                obj = intent(project(all_of(
                    compare(op, variable("n"), Literal(value=130)),
                    relation("mass", subject=variable("g"), value=variable("n")),
                ), bindings=(("g", "entity"), ("n", "integer"))), ("mass",))
                self.assertEqual(self.keys(evaluate(obj, self.graph)), names)

    def test_boolean_literals_and_string_equality(self):
        obj = intent(project(relation("reviewed", subject=variable("g"), value=Literal(value=True))),
                     ("reviewed",))
        self.assertEqual(self.keys(evaluate(obj, self.graph)), {"direct"})
        obj = intent(Boolean(origin=ORIGIN, where=compare("eq", Literal(value="A"), Literal(value="a"))), ())
        self.assertFalse(evaluate(obj, self.graph))

    def test_boolean_existence_true_and_false(self):
        for organism, expected in (("human", True), ("absent", False)):
            with self.subTest(organism=organism):
                obj = intent(Boolean(origin=ORIGIN, where=exists("g", relation(
                    "organism", subject=variable("g"), organism=entity(organism)
                ))), ("organism",))
                self.assertIs(evaluate(obj, self.graph), expected)
        # This is false only under the supplied finite interpretation, not proof about a live graph.

    def test_existential_correlation_and_empty_witness_set(self):
        self.graph["relations"]["record_organism"]["rows"] = [["r3", "human"]]
        self.assertEqual(self.keys(evaluate(contextual(), self.graph)), {"shared"})
        self.graph["relations"]["record_organism"]["rows"] = []
        self.assertEqual(evaluate(contextual(), self.graph), set())

    def test_variable_alpha_renaming_preserves_meaning(self):
        data = json.loads(contextual().model_dump_json())
        data["answer"]["bindings"][0]["name"] = "renamed"
        data["answer"]["fields"] = ["renamed"]

        def rename(node):
            if isinstance(node, dict):
                if node.get("op") == "var" and node["name"] == "g":
                    node["name"] = "renamed"
                for child in node.values():
                    rename(child)
            elif isinstance(node, list):
                for child in node:
                    rename(child)

        rename(data)
        self.assertEqual(evaluate(parse_intent(json.dumps(data)), self.graph), evaluate(contextual(), self.graph))

    def test_sibling_existentials_can_reuse_local_names(self):
        obj = intent(Boolean(origin=ORIGIN, where=all_of(
            exists("g", relation("organism", subject=variable("g"), organism=entity("human"))),
            exists("g", relation("organism", subject=variable("g"), organism=entity("mouse"))),
        )), ("organism",))
        self.assertTrue(evaluate(obj, self.graph))

    def test_nested_exists_can_correlate_with_outer_variable(self):
        obj = intent(Boolean(origin=ORIGIN, where=exists("g", exists("r", all_of(
            relation("recorded_in", subject=variable("g"), record=variable("r")),
            relation("record_organism", record=variable("r"), organism=entity("human")),
        )))), ("recorded_in", "record_organism"))
        self.assertTrue(evaluate(obj, self.graph))

    def test_unknown_fixture_relation_is_not_an_empty_known_relation(self):
        del self.graph["relations"]["organism"]
        with self.assertRaisesRegex(ValueError, "no interpretation"):
            evaluate(direct(), self.graph)

    def test_fixture_signature_cannot_silently_change_types(self):
        self.graph["relations"]["organism"]["types"] = ["entity", "string"]
        with self.assertRaisesRegex(ValueError, "signature mismatch"):
            evaluate(direct(), self.graph)

    def test_no_other_source_entity_can_match(self):
        self.assertNotEqual(atom("entity", "human", "synthetic"), atom("entity", "human", "other"))


if __name__ == "__main__":
    unittest.main()
