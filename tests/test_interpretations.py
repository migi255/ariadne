"""Interpretation foundation: configured path witnesses and separately held semantic authority; offline."""

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from rdflib import Dataset, URIRef

from ariadne.ask import AskRuntime
from ariadne.documents import Support
from ariadne.evidence import SCHEMA_VERSION, Discovery, EvidenceStore, Interpretation, PathFinding, describe
from ariadne.http_source import HttpSource
from ariadne.ir import GraphScope, Parameter, Signature
from ariadne.provider import ScriptedProvider
from ariadne.sparql import LocalDatasetSource, LocalSource, RelationBinding, witness_plan
from examples import VIEW
from grounding import graph
from test_stage3 import PROFILE

CONFIG = json.loads(PROFILE.read_text())
ENTITIES = CONFIG["entities"]
SIGNATURE = Signature(name="contextual_link", parameters=(Parameter(name="subject", type="entity"),
                                                          Parameter(name="organism", type="entity")))
CANDIDATES = CONFIG["relations"]["contextual_link"]["candidates"]
RIGHT = RelationBinding(signature=SIGNATURE, triples=tuple(tuple(t) for t in CANDIDATES[1]["triples"]))
REVERSED = RelationBinding(signature=SIGNATURE, triples=tuple(tuple(t) for t in CANDIDATES[0]["triples"]))
MEANING = CONFIG["relations"]["contextual_link"]["description"]


def seed(subject, organism="human"):
    return {"subject": ENTITIES[subject], "organism": ENTITIES[organism]}


class InterpretationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "knowledge.sqlite"
        self.source = LocalSource(VIEW, graph())
        self.store = EvidenceStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.profile = AskRuntime(self.source, ScriptedProvider([]), PROFILE, Path(self.temp.name) / "ask",
                                  knowledge_path=self.path).profile_hash

    def witness(self, binding=RIGHT, seeds=(seed("contextual"),), source=None):
        """Seed witnesses through the ordinary admission path, as Ask runs them."""
        source, receipts, supported = source or self.source, [], 0
        for item in seeds:
            request = source.prepare(witness_plan(source.view, binding, item))
            supported += source.execute(request, self.store).values is True
            receipts.append(request.id)
        finding = self.store._record_path(source.view, binding, receipts) if supported else None
        return {"finding": finding, "supported": supported, "probes": len(receipts)}

    def configured(self, finding, **changes):
        return self.store._record_interpretation(finding.id, SIGNATURE, MEANING, basis="configured",
                                                 profile_sha256=changes.pop("profile", self.profile), **changes)

    def status(self, interpretation, source=None, profile=None):
        return self.store.interpretation_status(interpretation.id, source or self.source, profile or self.profile)

    def test_one_seed_is_witness_level_and_more_seeds_are_sampled_never_universal(self):
        one = self.witness()["finding"]
        self.assertEqual((one.kind, one.evidence, one.sample, one.scope.mode), ("path", "witness", (1, 1), "local"))
        self.assertIn("witness evidence", describe(one))
        self.assertIn("Nothing is claimed about other entities or about meaning", describe(one))
        mixed = self.witness(seeds=(seed("contextual"), seed("direct")))["finding"]
        self.assertEqual((mixed.evidence, mixed.sample), ("witness", (1, 2)))
        two = self.witness(seeds=(seed("contextual"), seed("shared")))["finding"]
        self.assertEqual((two.evidence, two.sample), ("sampled", (2, 2)))
        none = self.witness(binding=REVERSED)
        self.assertEqual((none["finding"], none["supported"], none["probes"]), (None, 0, 1))
        with self.assertRaises(ValueError):  # The class follows the evidence; it cannot be upgraded.
            PathFinding.model_validate(one.model_dump() | {"evidence": "sampled"})
        forged = one.model_copy(update={"id": "forged", "seeds": (tuple(sorted(seed("shared").items())),)})
        self.store._write(forged.id, json.loads(forged.model_dump_json()), insert=True, table="findings")
        self.assertTrue(self.store.finding_status(one.id, self.source).eligible)
        self.assertFalse(self.store.finding_status("forged", self.source).eligible)  # Seeds must match the receipts.
        variant = RelationBinding(signature=SIGNATURE, triples=tuple(reversed(RIGHT.triples)))
        with self.assertRaisesRegex(ValueError, "not a distinct local witness run"):  # Another path's receipts never count.
            self.store._derive_path(VIEW, variant, one.receipts)

    def test_configured_meaning_is_bound_to_its_profile_and_adds_no_evidence(self):
        finding = self.witness()["finding"]
        interpretation = self.configured(finding, proposed_by="model:scripted")  # A model may propose.
        status = self.status(interpretation)
        self.assertTrue(status.eligible, status.reasons)
        self.assertIn("witness-level evidence; it does not extend the path to other entities", status.notes[0])
        self.assertEqual(self.store.finding(finding.id), finding)  # The Finding is untouched by its interpretation.
        changed = self.status(interpretation, profile="0" * 64)
        self.assertIn("curated profile changed", changed.reasons)
        with self.assertRaises(ValueError):
            self.configured(finding, profile=None)

    def test_only_an_operator_can_approve(self):
        finding = self.witness()["finding"]
        for approver in (None, "model:gpt", "researcher:alice"):
            with self.subTest(approver=approver), self.assertRaises(ValueError):
                self.store._record_interpretation(finding.id, SIGNATURE, MEANING, basis="operator", approved_by=approver)
        with self.assertRaises(ValueError):
            Interpretation.model_validate({"id": "x", "view": VIEW.model_dump(), "relation": SIGNATURE.model_dump(),
                                           "finding": finding.id, "meaning": MEANING, "basis": "model",
                                           "created_at": "2026-10-13T00:00:00+00:00"})
        approved = self.store._record_interpretation(finding.id, SIGNATURE, MEANING, basis="operator",
                                                     approved_by="operator:alice", proposed_by="model:gpt")
        self.assertTrue(self.status(approved).eligible)
        other = Signature(name="other_link", parameters=SIGNATURE.parameters)
        with self.assertRaisesRegex(ValueError, "relation its path Finding realizes"):
            self.store._record_interpretation(finding.id, other, MEANING, basis="operator", approved_by="operator:alice")
        forged = approved.model_copy(update={"id": "f" * 32, "relation": other})  # Stored around the write check.
        self.store._write(forged.id, json.loads(forged.model_dump_json()), insert=True, table="interpretations")
        self.assertIn("relation does not match its realizing finding", self.status(forged).reasons)

    def test_failed_evidence_revocation_and_source_change_block_meaning(self):
        finding = self.witness()["finding"]
        interpretation = self.configured(finding)
        changed = graph()
        changed.add((URIRef("urn:fixture:new"), URIRef("urn:fixture:recordedIn"), URIRef("urn:fixture:record9")))
        self.assertIn("supporting finding: source changed", self.status(interpretation, LocalSource(VIEW, changed)).reasons)
        receipt = finding.receipts[0]
        record = self.store.inspect(receipt)
        record["answer"]["values"], record["raw_result"] = False, json.dumps({"head": {}, "boolean": False})
        self.store._write(receipt, record)
        self.assertTrue(any(r.startswith("supporting finding: receipts") for r in self.status(interpretation).reasons))
        fresh = self.witness()["finding"]
        renewed = self.configured(fresh)
        self.store.revoke(fresh.id, finding=True)
        self.assertIn("supporting finding: revoked", self.status(renewed).reasons)
        again = self.configured(self.witness()["finding"])
        self.store.revoke(again.id, interpretation=True)
        self.assertIn("revoked", self.status(again).reasons)

    def test_document_support_and_competing_realizations_block_meaning(self):
        finding = self.witness()["finding"]
        missing = Support(resource_id="0" * 32, digest="0" * 64, locator="chars:0:1")
        supported = self.configured(finding, resource_support=(missing,))
        self.assertIn("reviewed document support unavailable or changed", self.status(supported).reasons)
        plain = self.configured(finding)
        self.assertTrue(self.status(plain).eligible)
        variant = RelationBinding(signature=SIGNATURE, triples=tuple(reversed(RIGHT.triples)))  # Another realization.
        rival = self.configured(self.witness(binding=variant)["finding"])
        for record in (plain, rival):
            self.assertIn("competing interpretations realize this relation differently", self.status(record).reasons)

    def test_superseded_profile_meaning_neither_applies_nor_rivals(self):
        old = self.configured(self.witness()["finding"], profile="0" * 64)
        variant = RelationBinding(signature=SIGNATURE, triples=tuple(reversed(RIGHT.triples)))
        new = self.configured(self.witness(binding=variant)["finding"])
        self.assertIn("curated profile changed", self.status(old).reasons)
        self.assertTrue(self.status(new).eligible, self.status(new).reasons)
        self.assertEqual(self.store.eligible_interpretation(SIGNATURE, self.source, self.profile)[0], new)
        self.store._record_interpretation(old.finding, SIGNATURE, MEANING, basis="operator", approved_by="operator:alice")
        self.assertIn("competing interpretations realize this relation differently", self.status(new).reasons)
        self.assertIsNone(self.store.eligible_interpretation(SIGNATURE, self.source, self.profile))

    def test_meaning_never_widens_scope_or_reaches_other_sources(self):
        interpretation = self.configured(self.witness()["finding"])
        named = LocalDatasetSource(VIEW, Dataset(), GraphScope(mode="named_set", graphs=("urn:g:x",)))
        self.assertIn("supporting finding: outside the authorized view", self.status(interpretation, named).reasons)
        remote = HttpSource(VIEW, "http://sparql.invalid/sparql")
        self.assertIn("supporting finding: source changed", self.status(interpretation, remote).reasons)
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):  # No remote witness probes.
            self.witness(source=remote)
        self.assertEqual(remote.query_count, 0)

    def test_historical_stage4_records_stay_readable_but_activate_nothing(self):
        runtime = AskRuntime(self.source, ScriptedProvider([]), PROFILE, Path(self.temp.name) / "ask", knowledge_path=self.path)
        self.assertEqual(runtime.explore(("contextual_link",))["status"], "complete")
        finding, when = self.store.findings()[0], "2026-01-01T00:00:00+00:00"
        discovery = Discovery(id="d" * 32, binding=finding.binding, view=VIEW, source_sha256=self.source.revision,
                              observations=("o" * 32,), profile_sha256=self.profile, semantic_support=MEANING,
                              created_at=when, validated_at=when)  # As Stage 4 wrote it.
        self.store._write(discovery.id, json.loads(discovery.model_dump_json()), insert=True, table="discoveries")
        self.store._db.execute("DROP TABLE interpretations")
        self.store._db.execute("PRAGMA user_version = 3")  # As written before interpretations existed.
        self.store._db.commit()
        self.store.close()
        reader = EvidenceStore(self.path, read_only=True)
        try:
            self.assertEqual((reader.interpretations(), reader.discoveries()[0]), ((), discovery))
            self.assertEqual(reader._db.execute("PRAGMA user_version").fetchone()[0], 3)
        finally:
            reader.close()
        self.store = EvidenceStore(self.path)
        self.assertEqual(self.store._db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.store.discoveries(), (discovery,))
        self.assertIsNone(self.store.eligible_interpretation(SIGNATURE, self.source, self.profile))  # Not authority.
        interpretation = self.configured(self.witness()["finding"])
        self.assertEqual(self.store.interpretations(), (interpretation,))
        self.store.close()
        with sqlite3.connect(self.path) as db:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        with self.assertRaisesRegex(ValueError, "newer than this Ariadne"):
            EvidenceStore(self.path)
        self.store = EvidenceStore(":memory:")


if __name__ == "__main__":
    unittest.main()
