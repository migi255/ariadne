"""The plan-lowering cache stores query text only; it never stands in for admission or authorization."""

from pathlib import Path
import tempfile
import unittest

from rdflib import URIRef

from ariadne.evidence import EvidenceStore
from ariadne.http_source import HttpSource
from ariadne.sparql import LocalDatasetSource, RelationBinding, _compile, _lower
from test_graph_scope import BINDING, DATA, NARROW, SIGNATURE, VIEW, fixture, plan


def scoped(scope=DATA, graphs=None):
    graphs = graphs or scope.graphs
    return plan(RelationBinding(signature=SIGNATURE, triples=BINDING.triples, graphs=(graphs, graphs)), scope)


class CompileCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(Path(self.temp.name) / "e.sqlite")
        self.addCleanup(self.store.close)

    def test_a_cached_plan_is_still_refused_where_it_is_not_authorized(self):
        _compile(scoped(), 200)  # Warm the cache with a plan that is valid in general.
        self.assertGreater(_lower.cache_info().currsize, 0)
        narrowed = LocalDatasetSource(VIEW, fixture(), NARROW)
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            narrowed.prepare(scoped())
        with self.assertRaisesRegex(ValueError, "exceeds the authorized view"):
            HttpSource(VIEW, "http://sparql.invalid/sparql").prepare(scoped())
        self.assertEqual((narrowed.query_count, len(narrowed._issued)), (0, 0))

    def test_cached_compilation_is_not_cached_permission_to_execute(self):
        source = LocalDatasetSource(VIEW, fixture(), DATA)
        first = source.prepare(scoped())
        second = source.prepare(scoped())  # Same plan, cache hit: still a distinct single-use request.
        self.assertNotEqual(first.id, second.id)
        source.execute(first, self.store)
        with self.assertRaisesRegex(ValueError, "Unknown, consumed or tampered"):
            source.execute(first, self.store)
        other = LocalDatasetSource(VIEW, fixture(), DATA)  # Same content, never issued this request.
        with self.assertRaisesRegex(ValueError, "Unknown, consumed or tampered"):
            other.execute(second, self.store)
        changed = fixture()
        changed.graph(URIRef("urn:g:entries")).add((URIRef("urn:e:glycan3"), URIRef("urn:p:entry"), URIRef("urn:e:new")))
        stale = LocalDatasetSource(VIEW, changed, DATA)
        request = stale.prepare(scoped())
        stale._dataset.graph(URIRef("urn:g:entries")).remove((None, None, None))  # Source changes after preparation.
        with self.assertRaisesRegex(ValueError, "Source changed"):
            stale.execute(request, self.store)

    def test_invalid_plans_fail_every_time_and_changes_are_new_keys(self):
        bad = scoped().model_copy(update={"basis": " "})
        for _ in range(2):  # Exceptions are not cached.
            with self.assertRaisesRegex(ValueError, "Manual grounding basis required"):
                _compile(bad, 200)
        narrowed = scoped(graphs=("urn:g:entries", "urn:g:sequences"))
        self.assertNotEqual(_compile(scoped(), 200)[0], _compile(narrowed, 200)[0])
        self.assertIn("urn:g:partner", _compile(scoped(), 200)[0])
        self.assertNotIn("urn:g:partner", _compile(narrowed, 200)[0])


if __name__ == "__main__":
    unittest.main()
