"""M1a: Finding lifecycle on graph-occurrence evidence (docs/IMPLEMENTATION_PLAN.md); offline."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from rdflib import URIRef

from ariadne.evidence import SCHEMA_VERSION, EvidenceStore, Finding, describe, freshness_state
from ariadne.exploration import observe_graph_occurrence, scope_binding
from ariadne.http_source import HttpSource
from ariadne.ir import GraphOccurrenceIntent, Requirement
from ariadne.sparql import GroundedPlan, LocalDatasetSource, LocalSource, RelationBinding
from test_graph_scope import BINDING, DATA, ENTRY, NARROW, SEQUENCE, SIGNATURE, VIEW, fixture, plan


def changed(graph, triple=("urn:e:glycan3", ENTRY, "urn:e:entryD")):
    dataset = fixture()
    dataset.graph(URIRef(graph)).add(tuple(URIRef(term) for term in triple))
    return dataset


class FindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "evidence.sqlite"
        self.source = LocalDatasetSource(VIEW, fixture(), DATA)
        self.store = EvidenceStore(self.path)
        self.addCleanup(lambda: self.store.close())

    def observe(self, predicate, scope=DATA, source=None, store=None):
        return observe_graph_occurrence(source or self.source, store or self.store, predicate, scope)

    def status(self, finding, source=None, **kwargs):
        return self.store.finding_status(finding.id, source or self.source, **kwargs)

    def answer(self, binding=None, source=None):
        source = source or self.source
        binding = binding or RelationBinding(signature=SIGNATURE, triples=BINDING.triples, graphs=(DATA.graphs, DATA.graphs))
        return source.execute(source.prepare(plan(binding, DATA)), self.store)

    def test_findings_rest_on_validated_receipts_and_tampering_disqualifies_them(self):
        result = self.observe(SEQUENCE)
        finding = result["finding"]
        self.assertEqual((finding.evidence, finding.graphs, finding.receipts, finding.observation),
                         ("exhaustive", ("urn:g:sequences", "urn:g:structure"), (result["answer"].evidence.key,),
                          result["observation"].id))
        self.assertTrue(self.status(finding).eligible)
        # A consistent-looking rewrite (valid checksum, matching answer) no longer supports the claim.
        receipt = finding.receipts[0]
        record = self.store.inspect(receipt)
        forged = result["answer"].model_copy(update={"graphs": ("urn:g:structure",)})
        record.update(raw_result=json.dumps({"head": {"vars": ["g"]}, "results": {"bindings": [
            {"g": {"type": "uri", "value": "urn:g:structure"}}]}}), answer=forged.model_dump(mode="json"))
        self.store._write(receipt, record)
        self.assertIn("receipts missing, tampered or not supporting this claim and evidence class",
                      self.status(finding).reasons)
        # Raw byte tampering breaks the receipt checksum.
        other = self.observe(ENTRY)["finding"]
        self.store._db.execute("UPDATE receipts SET document=replace(document, 'urn:g:partner', 'urn:g:system') WHERE id=?",
                               (other.receipts[0],))
        self.assertFalse(self.status(other).eligible)
        # Findings come only from this store's scoped receipts.
        with self.assertRaises(KeyError):
            self.store._record_findings("no-such-receipt")
        legacy = LocalSource(VIEW, fixture().graph(URIRef("urn:g:structure")))
        unscoped = legacy.execute(legacy.prepare(plan(BINDING, None)), self.store)
        with self.assertRaisesRegex(ValueError, "enumerated graph scope"):
            self.store._record_findings(unscoped.evidence.key)

    def test_evidence_classes_are_derived_enforced_and_limit_wording(self):
        exhaustive = self.observe(SEQUENCE)["finding"]
        self.answer()  # Execution teaches witness-level occurrence only.
        witnesses = {f.predicate: f for f in self.store.findings() if f.evidence == "witness"}
        self.assertEqual(witnesses[SEQUENCE].graphs, ("urn:g:sequences", "urn:g:structure"))
        self.assertEqual(witnesses[ENTRY].graphs, ("urn:g:entries", "urn:g:partner"))
        self.assertTrue(all(self.status(f).eligible for f in witnesses.values()))
        self.assertIn("has witnesses in exactly", describe(exhaustive))
        self.assertIn("Nothing is claimed about graphs outside that scope", describe(exhaustive))
        self.assertIn("at least one witness", describe(witnesses[ENTRY]))
        self.assertIn("were not examined", describe(witnesses[ENTRY]))
        # A witness can never be read back as exhaustive, and no receipt supports a sampled claim yet.
        for upgrade in ({"evidence": "exhaustive"}, {"evidence": "sampled", "sample": (2, 2), "method": "first-n"}):
            forged = witnesses[ENTRY].model_copy(update={"id": "forged-" + upgrade["evidence"]} | upgrade)
            self.store._write(forged.id, json.loads(forged.model_dump_json()), insert=True, table="findings")
            self.assertFalse(self.status(forged).eligible, upgrade)
        sampled = Finding.model_validate(witnesses[ENTRY].model_dump() | {"evidence": "sampled", "sample": (3, 5),
                                                                          "method": "index order (biased)"})
        self.assertIn("3 of 5 sampled items (index order (biased))", describe(sampled))
        for bad in ({"sample": None}, {"sample": (6, 5)}, {"method": None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Finding.model_validate(sampled.model_dump() | bad)
        for text in map(describe, (exhaustive, witnesses[ENTRY], sampled)):
            self.assertNotRegex(text.lower(), r"\b(always|all|every|universal)\b")

    def test_witness_evidence_is_never_used_as_an_exhaustive_graph_set(self):
        self.answer()
        result = scope_binding(BINDING, self.source, self.store, DATA)
        self.assertEqual(result["requirements"], (Requirement(kind="graph_occurrence", target=SEQUENCE),
                                                  Requirement(kind="graph_occurrence", target=ENTRY)))

    def test_eligibility_tracks_scope_freshness_dependencies_contradiction_and_revocation(self):
        narrow = self.observe(ENTRY, NARROW)["finding"]
        wide = self.observe(ENTRY)["finding"]
        # A change outside a Finding's scope leaves it eligible; inside, it is ineligible.
        edited = LocalDatasetSource(VIEW, changed("urn:g:partner"), DATA)
        self.assertEqual((self.status(narrow, edited).eligible, self.status(narrow, edited).freshness), (True, "unchanged"))
        self.assertIn("source changed", self.status(wide, edited).reasons)
        emptied = fixture()
        emptied.remove_graph(emptied.graph(URIRef("urn:g:entries")))
        self.assertIn("source changed", self.status(narrow, LocalDatasetSource(VIEW, emptied, DATA)).reasons)
        # Narrowing the authorized view excludes Findings over graphs that left it.
        narrowed = LocalDatasetSource(VIEW, fixture(), NARROW)
        self.assertIn("outside the authorized view", self.status(wide, narrowed).reasons)
        self.assertTrue(self.status(narrow, narrowed).eligible)
        # Dependencies are checked transitively.
        dependent = self.store._record_findings(wide.receipts[0], dependencies=(narrow.id,))[0]
        self.assertTrue(self.status(dependent).eligible)
        self.store.revoke(narrow.id, finding=True)
        self.assertIn("revoked", self.status(narrow).reasons)
        self.assertIn(f"dependency {narrow.id} ineligible", self.status(dependent).reasons)
        # Revoking the supporting observation disqualifies its Finding.
        self.store.revoke(wide.observation, observation=True)
        self.assertIn("supporting observation revoked or mismatched", self.status(wide).reasons)

    def test_engine_inconsistency_becomes_an_unresolved_contradiction(self):
        self.answer()
        witness = next(f for f in self.store.findings() if f.evidence == "witness" and f.predicate == ENTRY)
        raw = json.dumps({"head": {"vars": ["g"]}, "results": {"bindings": [{"g": {"type": "uri", "value": "urn:g:entries"}}]}})
        with patch.object(self.source, "_read", return_value=raw):
            inconsistent = self.observe(ENTRY)["finding"]
        self.assertEqual(inconsistent.graphs, ("urn:g:entries",))
        for finding in (witness, inconsistent):
            self.assertIn("unresolved contradiction", self.status(finding).reasons)
        self.assertIsNone(scope_binding(BINDING, self.source, self.store, DATA)["binding"])
        self.store.revoke(inconsistent.id, finding=True)  # A human or recheck resolves it; nothing is averaged.
        self.assertTrue(self.status(witness).eligible)
        self.assertEqual(self.observe(ENTRY)["finding"].graphs, ("urn:g:entries", "urn:g:partner"))

    def test_remote_indicators_only_fail_to_detect_change(self):
        start = datetime(2026, 10, 12, tzinfo=timezone.utc)
        indicators = (("@source", "s"), ("urn:g:entries", "triples=2"), ("urn:g:sequences", "triples=2"),
                      ("urn:g:structure", "triples=4"))
        remote = Finding(id="r", view=VIEW, predicate=ENTRY, graphs=("urn:g:entries",), scope=NARROW, evidence="exhaustive",
                         freshness="indicator", fingerprints=indicators, max_age_seconds=3600, receipts=("r",),
                         observed_at=start.isoformat())
        same = dict(indicators)
        self.assertEqual(freshness_state(remote, same, start + timedelta(minutes=5)), "no change detected")
        self.assertEqual(freshness_state(remote, same, start + timedelta(hours=2)), "expired")
        self.assertEqual(freshness_state(remote, same | {"urn:g:entries": "triples=3"}, start), "changed")
        local = self.observe(ENTRY, NARROW)["finding"]
        self.assertEqual(freshness_state(local, self.source.graph_fingerprints, start), "unchanged")
        for bad in ({"max_age_seconds": None}, {"freshness": "content", "fingerprints": indicators[:1]},
                    {"fingerprints": indicators[1:]}):  # An indicator Finding must name its exact source identity.
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Finding.model_validate(remote.model_dump() | bad)
        # Without supporting receipts, and through a local source, an indicator Finding is never eligible.
        self.store._write(remote.id, json.loads(remote.model_dump_json()), insert=True, table="findings")
        self.assertFalse(self.status(remote).eligible)
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            HttpSource(VIEW, "http://sparql.invalid/sparql").prepare(plan(BINDING.model_copy(), DATA))

    def test_reuse_after_reopen_issues_no_probes(self):
        first = [self.observe(p)["finding"] for p in (SEQUENCE, ENTRY)]
        self.store.close()
        self.store = EvidenceStore(self.path)
        again = [self.observe(p) for p in (SEQUENCE, ENTRY)]
        self.assertEqual([r["probes"] for r in again], [0, 0])
        self.assertEqual([r["finding"].id for r in again], [f.id for f in first])
        self.assertIsNotNone(scope_binding(BINDING, self.source, self.store, DATA)["binding"])
        self.assertEqual(self.source.query_count, 2)

    def test_success_reuse_and_repetition_never_strengthen_findings(self):
        finding = self.observe(SEQUENCE)["finding"]
        before = self.store._db.execute("SELECT document, sha256 FROM findings WHERE id=?", (finding.id,)).fetchone()
        for _ in range(3):
            self.observe(SEQUENCE)
            self.answer()
        after = self.store._db.execute("SELECT document, sha256 FROM findings WHERE id=?", (finding.id,)).fetchone()
        self.assertEqual(before, after)
        self.assertEqual(sum(f.evidence == "witness" for f in self.store.findings()), 2)  # Repetition is deduplicated.
        self.assertFalse({"confidence", "count", "uses", "score", "votes", "meaning"} & set(Finding.model_fields))
        self.assertIn("structural finding only; no approved semantic interpretation",
                      self.status(finding, use="semantic").reasons)

    def test_witness_recording_is_observable_atomic_and_never_breaks_the_answer(self):
        answer = self.answer()
        learning = self.store.inspect(answer.evidence.key)["learning"]
        learned = [self.store.finding(i) for i in learning["findings"]]
        self.assertEqual((learning["error"], sorted(f.predicate for f in learned)), (None, [ENTRY, SEQUENCE]))
        self.assertTrue(all(f.evidence == "witness" for f in learned))
        self.assertTrue(all(not self.status(f, use="semantic").eligible for f in learned))
        self.assertEqual(self.store.interpretations(), ())  # Execution never creates interpretations.
        # Fail while recording the second of two claims: nothing partial is kept, the answer stands.
        other = EvidenceStore(Path(self.temp.name) / "other.sqlite")
        self.addCleanup(other.close)
        real, calls = uuid.uuid4, []
        def flaky():
            calls.append(1)
            if len(calls) == 2:
                raise ValueError("injected recording failure")
            return real()
        request = self.source.prepare(plan(RelationBinding(signature=SIGNATURE, triples=BINDING.triples,
                                                           graphs=(DATA.graphs, DATA.graphs)), DATA))
        with patch("ariadne.evidence.uuid4", side_effect=flaky), self.assertLogs("ariadne.evidence", "WARNING") as logs:
            kept = self.source.execute(request, other)
        self.assertEqual(kept.values, answer.values)
        self.assertEqual(other._validated_receipt(kept.evidence.key)[1], kept)
        failure = other.inspect(kept.evidence.key)["learning"]
        self.assertEqual((failure["findings"], other.findings()), ([], ()))
        self.assertIn("injected recording failure", failure["error"])
        self.assertIn(kept.evidence.key, logs.output[0])

    def test_pre_finding_observations_are_adopted_once_and_revocation_is_not_bypassed(self):
        request = self.source.prepare(GroundedPlan(intent=GraphOccurrenceIntent(view=VIEW, predicate=SEQUENCE),
                                                   relations=(), entities=(), basis="Pre-M1a probe", graph_scope=DATA))
        self.source.execute(request, self.store)
        legacy = self.store._observe_graph_occurrence(request.id)  # As recorded before Findings existed.
        self.store._db.execute("DROP TABLE findings")
        self.store._db.execute("PRAGMA user_version = 1")  # A version-1 store, as written before M1a.
        self.store._db.commit()
        self.store.close()
        reader = EvidenceStore(self.path, read_only=True)
        try:
            self.assertEqual((reader.findings(), reader.observation(legacy.id).id), ((), legacy.id))
            self.assertEqual(reader._db.execute("PRAGMA user_version").fetchone()[0], 1)  # Read-only never migrates.
        finally:
            reader.close()
        self.store = EvidenceStore(self.path)
        self.assertEqual(self.store._db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.store._validated_receipt(legacy.receipt_id)[0].id, legacy.receipt_id)  # History intact.
        adopted = self.observe(SEQUENCE)
        self.assertEqual((adopted["probes"], adopted["finding"].observation), (0, legacy.id))
        self.store.revoke(adopted["finding"].id, finding=True)
        self.assertEqual(self.observe(SEQUENCE)["probes"], 1)
        tables = {r[0] for r in self.store._db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertLessEqual({"findings", "explorations"}, tables)  # Every additive migration step applied.


if __name__ == "__main__":
    unittest.main()
