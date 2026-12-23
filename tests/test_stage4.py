"""Bounded discovery proof; finite meanings authored independently of RDF/compiler."""
import copy
import io
import time
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from rdflib import URIRef

from ariadne.ask import AskRuntime, ReconLimits
from ariadne.evidence import EvidenceStore
from ariadne.ir import Parameter, Signature, parse_intent
from ariadne.provider import ScriptedProvider
from ariadne.sparql import LocalSource
from ariadne.web import make_server
from examples import VIEW, all_of, direct, entity, intent, project, relation, variable
from grounding import graph
from reference import evaluate, load_fixture
from test_stage3 import PROFILE, DIRECT, proposal, wrap

QUESTION = 'Which glycans have recorded human associations?'
NAME = 'contextual_link'


def authored():
    data = proposal(direct(), QUESTION)
    data['signatures'][1] = {'name': NAME, 'parameters': [
        {'name': 'subject', 'type': 'entity'}, {'name': 'organism', 'type': 'entity'}]}
    data['answer']['where']['items'][1]['symbol'] = NAME
    return data


class Stage4Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = LocalSource(VIEW, graph())
        self.root = self.base / 'ask'
        self.knowledge = self.base / 'knowledge.sqlite'
        self.config = json.loads(PROFILE.read_text())

    def runtime(self, *, limits=None, responses=None, source=None):
        profile = self.base / 'profile.json'
        profile.write_text(json.dumps(self.config))
        provider = ScriptedProvider(responses if responses is not None else [wrap(authored())] * 5)
        runtime = AskRuntime(source or self.source, provider, profile, self.root,
                             knowledge_path=self.knowledge, recon_limits=limits)
        return runtime, provider

    def store(self):
        store = EvidenceStore(self.knowledge)
        self.addCleanup(store.close)
        return store

    def assert_rows(self, result):
        self.assertEqual(result['status'], 'complete', result)
        # Hand-authored extension; never extracted from discovered template or RDF query.
        fixture = load_fixture()
        fixture['relations'][NAME] = {'roles': ['subject', 'organism'], 'types': ['entity', 'entity'],
                                     'rows': [['contextual', 'human'], ['shared', 'human']]}
        expected = evaluate(parse_intent(json.dumps(authored())), fixture)
        self.assertEqual({row[0]['key'] for row in result['answer']['values']},
                         {row[0][2] for row in expected})
        self.assertEqual(len(result['answer']['values']), 2)  # Duplicate r1/r2 witnesses collapse.

    def test_discover_reuse_revoke_rediscover_exact_counts(self):
        runtime, provider = self.runtime()
        first = runtime.ask(QUESTION)
        self.assert_rows(first)
        self.assertEqual((provider.call_count, self.source.query_count), (1, 3))
        store = self.store()
        discovery = store.interpretations()[0]
        report = store._read('investigations', first['run_id'])
        self.assertEqual((report['probes'], report['rounds']), (2, 1))
        self.assertEqual([item['occurs'] for item in report['witnesses']], [False, True])
        second = runtime.ask(QUESTION)
        self.assert_rows(second)
        self.assertEqual((provider.call_count, self.source.query_count), (2, 4))
        report2 = store._read('investigations', second['run_id'])
        self.assertEqual((report2['probes'], report2['reused']), (0, [discovery.id]))
        store.revoke(discovery.id, interpretation=True)
        third = runtime.ask(QUESTION)
        self.assert_rows(third)
        self.assertEqual((provider.call_count, self.source.query_count), (3, 7))
        self.assertEqual(len(store.interpretations()), 2)
        self.assertEqual(store.interpretations()[0].status, 'revoked')
        self.assertIn('revoked', runtime.notes(first['run_id']))

    def test_explore_independent_and_ask_reuses(self):
        runtime, provider = self.runtime()
        states = []
        result = runtime.explore((NAME,), on_state=states.append)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual((provider.call_count, self.source.query_count), (0, 2))
        self.assertEqual(result['message'], runtime.notes(result['run_id']))
        for section in ('## Observed', '## Interpreted/validated', '## Unresolved', '## Limits / coverage'):
            self.assertIn(section, result['message'])
        self.assertIn('Investigating', states)
        self.assertEqual(states[-1], 'Complete')
        self.assert_rows(runtime.ask(QUESTION))
        self.assertEqual((provider.call_count, self.source.query_count), (1, 3))
        self.assertFalse((self.root / result['run_id']).exists())

    def test_reopen_and_delete_ask_artifacts_does_not_delete_support(self):
        runtime, _ = self.runtime()
        self.assert_rows(runtime.ask(QUESTION))
        shutil.rmtree(self.root)
        reopened, provider = self.runtime()
        self.assert_rows(reopened.ask(QUESTION))
        self.assertEqual((provider.call_count, self.source.query_count), (1, 4))
        self.assertEqual(len(self.store().interpretations()), 1)

    def test_observation_revocation_invalidates_dependency(self):
        runtime, _ = self.runtime()
        runtime.ask(QUESTION)
        store = self.store()
        store.revoke(store.interpretations()[0].finding, finding=True)
        self.assert_rows(runtime.ask(QUESTION))
        self.assertEqual(self.source.query_count, 6)

    def test_changed_source_revision_requires_new_observations(self):
        runtime, _ = self.runtime()
        runtime.ask(QUESTION)
        changed = graph()
        changed.add((URIRef('urn:fixture:human'), URIRef('urn:fixture:extra'), URIRef('urn:fixture:mouse')))
        source = LocalSource(VIEW, changed)
        runtime2, _ = self.runtime(source=source)
        self.assert_rows(runtime2.ask(QUESTION))
        self.assertEqual(source.query_count, 3)
        store = self.store()
        self.assertNotEqual(store.finding(store.interpretations()[0].finding).fingerprints, (('local', source.revision),))

    def test_curated_dependency_change_requires_revalidation(self):
        runtime, _ = self.runtime()
        runtime.ask(QUESTION)
        self.config['basis'] += ' Reviewed again.'
        runtime2, _ = self.runtime()
        self.assert_rows(runtime2.ask(QUESTION))
        self.assertEqual(self.source.query_count, 6)

    def test_exact_view_dependency_is_checked(self):
        runtime, _ = self.runtime()
        runtime.ask(QUESTION)
        store = self.store()
        other = VIEW.model_copy(update={'view': 'private'})
        self.assertIsNone(store.eligible_interpretation(runtime.signatures[NAME], LocalSource(other, graph()), runtime.profile_hash))

    def test_corrupt_support_receipt_is_not_reused(self):
        runtime, _ = self.runtime()
        runtime.ask(QUESTION)
        store = self.store()
        receipt = store.finding(store.interpretations()[0].finding).receipts[0]
        store._db.execute('UPDATE receipts SET document=? WHERE id=?', ('{}', receipt))
        store._db.commit()
        self.assert_rows(runtime.ask(QUESTION))
        self.assertEqual(self.source.query_count, 6)

    def test_semantically_tampered_support_answer_is_not_reused(self):
        runtime, _ = self.runtime()
        runtime.ask(QUESTION)
        store = self.store()
        receipt = store.finding(store.interpretations()[0].finding).receipts[0]
        record = store.inspect(receipt)
        record['raw_result'] = '{"head":{},"boolean":false}'
        store._write(receipt, record)
        self.assert_rows(runtime.ask(QUESTION))
        self.assertEqual(self.source.query_count, 6)

    def test_topology_without_curated_meaning_cannot_activate(self):
        self.config['relations'][NAME]['candidates'][1]['semantic_support'] = None
        runtime, _ = self.runtime()
        result = runtime.explore((NAME,))
        self.assertEqual(result['status'], 'unresolved')
        self.assertEqual(self.source.query_count, 2)
        store = self.store()
        self.assertEqual(store.interpretations(), ())
        self.assertTrue(result['investigation']['witnesses'][1]['occurs'])
        self.assertEqual(result['investigation']['findings'], [store.findings()[0].id])  # Structure, without meaning.
        self.assertIn(NAME, result['message'])

    def test_empty_observations_do_not_establish_absence(self):
        for candidate in self.config['relations'][NAME]['candidates']:
            candidate['seed']['subject'] = 'absent'
        runtime, _ = self.runtime()
        result = runtime.explore((NAME,))
        self.assertEqual(result['status'], 'unresolved')
        self.assertIn('not general absence', result['message'])
        self.assertEqual(self.store().interpretations(), ())

    def test_competing_supported_paths_are_unresolved(self):
        candidates = self.config['relations'][NAME]['candidates']
        candidates[0] = {'triples': [['?subject', 'urn:fixture:recordedIn', '?organism']],
                         'seed': {'subject': 'contextual', 'organism': 'r1'},
                         'semantic_support': 'Curated alternative meaning.'}
        runtime, _ = self.runtime()
        result = runtime.ask(QUESTION)
        self.assertEqual(result['status'], 'needs_user')
        self.assertEqual(self.source.query_count, 2)
        self.assertEqual(self.store().interpretations(), ())

    def test_probe_budget_never_activates_partial_search(self):
        # Positive first candidate; second candidate untested must not silently settle ambiguity.
        self.config['relations'][NAME]['candidates'].reverse()
        runtime, _ = self.runtime(limits=ReconLimits(max_probes=1))
        result = runtime.explore((NAME,))
        self.assertEqual(result['status'], 'unresolved')
        self.assertEqual(self.source.query_count, 1)
        self.assertEqual(self.store().interpretations(), ())

    def test_zero_budget_and_rounds_dispatch_zero(self):
        for limits in (ReconLimits(max_probes=0), ReconLimits(max_rounds=0)):
            with self.subTest(limits=limits):
                runtime, _ = self.runtime(limits=limits)
                result = runtime.explore((NAME,))
                self.assertEqual(result['status'], 'unresolved')
                self.assertEqual(self.source.query_count, 0)

    def test_depth_and_source_size_bounds_dispatch_zero(self):
        for limits in (ReconLimits(max_depth=1), ReconLimits(max_source_triples=1)):
            with self.subTest(limits=limits):
                runtime, _ = self.runtime(limits=limits)
                self.assertEqual(runtime.explore((NAME,))['status'], 'unresolved')
                self.assertEqual(self.source.query_count, 0)

    def test_repeated_equivalent_probes_stop(self):
        candidates = self.config['relations'][NAME]['candidates']
        candidates[1] = copy.deepcopy(candidates[0])
        runtime, _ = self.runtime()
        result = runtime.explore((NAME,))
        self.assertEqual(result['investigation']['stop'], 'repeated equivalent probe')
        self.assertEqual(self.source.query_count, 1)
        self.assertEqual(self.store().interpretations(), ())

    def test_deadline_before_dispatch(self):
        runtime, _ = self.runtime()
        with patch('ariadne.ask.time.monotonic', side_effect=[0, 31, 31]):
            result = runtime.explore((NAME,))
        self.assertEqual(result['status'], 'unresolved')
        self.assertEqual(self.source.query_count, 0)

    def test_late_witness_cannot_activate(self):
        runtime, _ = self.runtime()
        with patch('ariadne.ask.time.monotonic', side_effect=[0, 1, 2, 31]):
            result = runtime.explore((NAME,))
        self.assertEqual(self.source.query_count, 2)
        self.assertEqual(result['status'], 'unresolved')
        self.assertEqual(self.store().interpretations(), ())

    def test_result_byte_bound_fails_and_retains_failed_receipt(self):
        runtime, _ = self.runtime(limits=ReconLimits(max_bytes=1))
        run_id = 'a' * 32
        with self.assertRaisesRegex(ValueError, 'byte bound'):
            runtime.explore((NAME,), run_id=run_id)
        store = self.store()
        report = store._read('investigations', run_id)
        self.assertEqual(self.source.query_count, 1)
        self.assertEqual(store.interpretations(), ())
        receipt = store.inspect(report['receipts'][0])
        self.assertIsNone(receipt['raw_result'])
        self.assertIn('byte bound', receipt['error'])
        self.assertIn('no replay', report['stop'])

    def test_total_byte_budget_stops_before_next_probe(self):
        runtime, _ = self.runtime()
        first = runtime.explore((NAME,))
        store = self.store()
        size = len(store.inspect(first['investigation']['receipts'][0])['raw_result'].encode())
        store.revoke(store.interpretations()[0].id, interpretation=True)
        limited, _ = self.runtime(limits=ReconLimits(max_bytes=size))
        result = limited.explore((NAME,))
        self.assertEqual(result['investigation']['probes'], 1)
        self.assertEqual(result['status'], 'unresolved')

    def test_interrupt_preserves_completed_observation_never_replays(self):
        runtime, _ = self.runtime()
        actual_execute = self.source.execute
        calls = 0
        def interrupted(request, store):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise KeyboardInterrupt()
            return actual_execute(request, store)
        run_id = 'b' * 32
        with patch.object(self.source, 'execute', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                runtime.explore((NAME,), run_id=run_id)
        store = self.store()
        report = store._read('investigations', run_id)
        self.assertEqual(len(report['witnesses']), 1)
        self.assertEqual(report['probes'], 1)
        self.assertFalse(report['witnesses'][0]['occurs'])
        self.assertEqual(store.interpretations(), ())
        reopened, _ = self.runtime()
        self.assertEqual(self.source.query_count, 1)  # Opening never resumes.
        self.assertIn('no replay', reopened.notes(run_id))

    def test_known_ask_still_one_model_one_final_query_zero_recon(self):
        runtime, provider = self.runtime(responses=[wrap(proposal(direct(), DIRECT))])
        states = []
        result = runtime.ask(DIRECT, on_state=states.append)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual((provider.call_count, self.source.query_count), (1, 1))
        self.assertNotIn('Investigating', states)
        self.assertFalse(self.knowledge.exists())

    def test_malicious_and_invalid_intent_cannot_trigger_recon(self):
        bad = []
        for key, value in [('endpoint', 'https://evil.invalid'), ('sparql', 'DROP ALL'),
                           ('discoveries', []), ('knowledge_path', '/tmp/evil')]:
            data = authored(); data[key] = value; bad.append(data)
        data = authored(); data['view']['view'] = 'private'; bad.append(data)
        data = authored(); data['answer']['where']['op'] = 'union'; bad.append(data)
        data = authored(); data['answer']['where']['items'][1]['arguments'][0]['value']['name'] = 'unbound'; bad.append(data)
        runtime, _ = self.runtime(responses=[wrap(data) for data in bad])
        for _ in bad:
            self.assertEqual(runtime.ask(QUESTION)['status'], 'invalid_proposal')
        self.assertEqual(self.source.query_count, 0)
        self.assertFalse(self.knowledge.exists())

    def test_inferred_or_wording_mismatch_stops_before_recon(self):
        inferred = authored(); inferred['answer']['origin']['basis'] = 'inferred'
        wrong = authored(); wrong['question'] = DIRECT
        wrong = proposal(parse_intent(json.dumps(wrong)), DIRECT)
        runtime, _ = self.runtime(responses=[wrap(inferred), wrap(wrong)])
        self.assertEqual(runtime.ask(QUESTION)['status'], 'needs_user')
        self.assertEqual(runtime.ask(DIRECT)['status'], 'needs_user')
        self.assertEqual(self.source.query_count, 0)

    def test_mutated_source_stops_before_probes(self):
        runtime, _ = self.runtime()
        self.source._graph.add((URIRef('urn:fixture:human'), URIRef('urn:fixture:extra'), URIRef('urn:fixture:mouse')))
        self.assertEqual(runtime.ask(QUESTION)['status'], 'unsupported')
        self.assertEqual(self.source.query_count, 0)

    def test_scope_and_invalid_explore_objective_fail_before_dispatch(self):
        runtime, _ = self.runtime()
        for names in (('unknown',), (NAME, NAME), (), ('organism',)):
            with self.assertRaises(ValueError):
                runtime.explore(names)
        self.assertEqual(self.source.query_count, 0)

    def test_persistent_storage_cannot_be_inside_artifacts(self):
        with self.assertRaisesRegex(ValueError, 'outside'):
            AskRuntime(self.source, ScriptedProvider([]), PROFILE, self.root,
                       knowledge_path=self.root / 'knowledge.sqlite')

    def test_compiled_probe_bound_tampering_dispatches_zero(self):
        runtime, _ = self.runtime()
        binding, seed, _ = runtime.candidates[NAME][1]
        request = self.source.prepare(runtime._probe(binding, seed), max_rows=1, max_bytes=100)
        store = self.store()
        for field in ('max_rows', 'max_bytes'):
            with self.assertRaisesRegex(ValueError, 'tampered'):
                self.source.execute(request.model_copy(update={field: 2000}), store)
        self.assertEqual(self.source.query_count, 0)

    def test_duplicate_run_id_does_not_reexecute(self):
        runtime, _ = self.runtime()
        result = runtime.explore((NAME,))
        with self.assertRaises(Exception):
            runtime.explore((NAME,), run_id=result['run_id'])
        self.assertEqual(self.source.query_count, 2)

    def test_one_edge_existence_and_reversed_named_roles(self):
        self.config['relations'][NAME]['candidates'] = [{
            'triples': [['?organism', 'urn:fixture:recordedIn', '?subject']],
            'seed': {'subject': 'r1', 'organism': 'contextual'},
            'semantic_support': 'Curated reversed roles: record is subject; linked entity is organism.'}]
        runtime, _ = self.runtime()
        result = runtime.explore((NAME,))
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(self.source.query_count, 1)
        store = self.store()
        self.assertEqual(store.finding(store.interpretations()[0].finding).binding.triples[0][0], '?organism')

    def test_multiple_requirements_share_one_probe_budget(self):
        self.config['relations']['other_link'] = copy.deepcopy(self.config['relations'][NAME])
        self.config['relations']['other_link']['candidates'][0]['seed']['subject'] = 'direct'
        runtime, _ = self.runtime(limits=ReconLimits(max_probes=2))
        result = runtime.explore((NAME, 'other_link'))
        self.assertEqual(result['investigation']['probes'], 2)
        self.assertEqual(result['investigation']['rounds'], 1)
        self.assertEqual(result['investigation']['unresolved'], ['other_link'])
        self.assertEqual(len(self.store().interpretations()), 1)

    def test_investigation_never_removes_user_constraint_for_rows(self):
        data = authored()
        question = QUESTION + ' With mass below 100.'
        data = proposal(parse_intent(json.dumps(data)), question)
        data['signatures'].append({'name': 'mass', 'parameters': [
            {'name': 'subject', 'type': 'entity'}, {'name': 'value', 'type': 'integer'}]})
        origin = data['answer']['origin']
        data['answer']['bindings'].append({'name': 'm', 'type': 'integer'})
        data['answer']['where']['items'].extend([
            {'op': 'rel', 'origin': origin, 'symbol': 'mass', 'arguments': [
                {'name': 'subject', 'value': {'op': 'var', 'name': 'g'}},
                {'name': 'value', 'value': {'op': 'var', 'name': 'm'}}]},
            {'op': 'compare', 'origin': origin, 'operator': 'lt',
             'left': {'op': 'var', 'name': 'm'}, 'right': {'op': 'literal', 'value': 100}}])
        runtime, _ = self.runtime(responses=[wrap(data)])
        result = runtime.ask(question)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['answer']['values'], [])
        self.assertEqual(self.source.query_count, 3)
        query = runtime.artifact(result['run_id'], 'query.rq').decode()
        self.assertIn('< "100"', query)
        receipt = EvidenceStore(self.root / result['run_id'] / 'evidence.sqlite', read_only=True)
        try:
            self.assertIn(self.store().interpretations()[0].id,
                          receipt.inspect(runtime.inspect(result['run_id'])['receipt_id'])['request']['plan']['basis'])
        finally:
            receipt.close()

    def test_explore_http_surface_state_notes_and_invalid_scope(self):
        runtime, provider = self.runtime()
        class FakeServer:
            def __init__(self, address, handler): self.handler = handler
        with patch('ariadne.web.ThreadingHTTPServer', FakeServer):
            server = make_server(runtime, port=0)
        def invoke(method, path, body=b''):
            handler = object.__new__(server.handler)
            handler.path = path
            handler.headers = {'Content-Type': 'application/json', 'Content-Length': str(len(body))}
            handler.rfile = io.BytesIO(body)
            handler.wfile = io.BytesIO()
            handler.send_response = lambda status: setattr(handler, 'status', status)
            handler.send_header = lambda *args: None
            handler.end_headers = lambda: None
            getattr(handler, method)()
            return handler.status, handler.wfile.getvalue()
        status, _ = invoke('do_POST', '/api/explore', b'{"relations":["unknown"]}')
        self.assertEqual(status, 400)
        status, body = invoke('do_POST', '/api/explore', json.dumps({'relations': [NAME]}).encode())
        self.assertEqual(status, 202)
        run_id = json.loads(body)['run_id']
        for _ in range(150):
            _, body = invoke('do_GET', '/api/runs/' + run_id)
            result = json.loads(body)
            if result['result']: break
            time.sleep(0.02)
        self.assertEqual(result['state'], 'Complete')
        status, notes = invoke('do_GET', '/api/runs/' + run_id + '/notes')
        self.assertEqual(status, 200)
        self.assertIn(b'## Observed', notes)
        self.assertEqual((provider.call_count, self.source.query_count), (0, 2))


if __name__ == '__main__':
    unittest.main()
