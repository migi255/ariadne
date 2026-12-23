"""Deployment contracts use mocked HTTP responses, never target-host services."""
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

from ariadne.deployment import ConfigError, load_config, make_runtime, preflight, serve
from ariadne.evidence import EvidenceStore
from ariadne.http_source import HttpSource
from ariadne.ir import Boolean, Compare, Intent, Literal, Origin, parse_intent
from ariadne.provider import OpenAICompatibleProvider
from ariadne.sparql import GroundedPlan
from examples import VIEW, direct
from grounding import graph
from reference import evaluate, load_fixture
from test_stage3 import DIRECT, PROFILE, proposal, wrap


class Response:
    def __init__(self, body, *, mime='application/json', status=200, encoding='identity'):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {'Content-Type': mime, 'Content-Encoding': encoding}
        self.status = status
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, size): return self.body[:size]


def model_response(content='READY'):
    return Response({'choices': [{'message': {'content': content}}]})


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.profile = self.base / 'settings.toml'
        self.profile.write_text('''knowledge_dir = "knowledge"
artifact_dir = "query-artifacts"
[model]
base_url = "http://model.test:8080/v1"
name = "test-model"
[source]
endpoint = "http://sparql.test:8890/sparql/"
id = "synthetic"
view = "public"
''')
        clean = {key: value for key, value in os.environ.items() if not key.startswith('ARIADNE_')}
        self.environment = patch.dict(os.environ, clean, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def mapped(self):
        self.profile.write_text(self.profile.read_text() + '\nmappings = ' + json.dumps(str(PROFILE)) + '\n')

    def diagnostic(self, *, model=None, sparql=None, filesystem=None):
        runtime = make_runtime(load_config(self.profile))
        if isinstance(model, Exception): model_kw = {'side_effect': model}
        else: model_kw = {'return_value': model or model_response()}
        if isinstance(sparql, Exception): source_kw = {'side_effect': sparql}
        else: source_kw = {'return_value': sparql or Response({'head': {}, 'boolean': False})}
        with patch('ariadne.deployment.make_runtime', return_value=runtime), \
             patch.object(runtime.provider._opener, 'open', **model_kw) as model_call, \
             patch.object(runtime.source._opener, 'open', **source_kw) as source_call:
            if filesystem:
                with patch('ariadne.deployment._writable', side_effect=filesystem):
                    result = preflight(self.profile)
            else:
                result = preflight(self.profile)
        return result, runtime, model_call, source_call

    def test_minimal_config_defaults_and_empty_source_profile(self):
        config = load_config(self.profile)
        self.assertEqual(config.bind_host, '127.0.0.1')
        self.assertEqual(config.retention_seconds, 86400)
        self.assertEqual(config.knowledge_dir, str(self.base / 'knowledge'))
        self.assertEqual(config.artifact_dir, str(self.base / 'query-artifacts'))
        runtime = make_runtime(config)
        self.assertEqual(runtime.bindings, {})
        self.assertEqual(runtime.limits.max_probes, 0)
        self.assertIn('Never infer RDF structure', runtime.sparql_skill)

    def test_unknown_profile_and_extra_fields_rejected_without_network(self):
        with self.assertRaisesRegex(ConfigError, 'unknown profile'):
            load_config(self.base / 'missing.toml')
        self.profile.write_text('api_key="NEVER-PRINT-THIS"\n' + self.profile.read_text())
        with self.assertRaises(ConfigError) as caught:
            load_config(self.profile)
        self.assertNotIn('NEVER-PRINT-THIS', str(caught.exception))
        self.assertFalse(preflight(self.profile)['ok'])

    def test_named_profile_selection_no_inheritance(self):
        folder = self.base / 'profiles'; folder.mkdir()
        (folder / 'chosen.toml').write_text(self.profile.read_text())
        with patch('ariadne.deployment.Path', wraps=Path):
            previous = Path.cwd()
            try:
                os.chdir(self.base)
                self.assertEqual(load_config('chosen').source.id, 'synthetic')
                with self.assertRaises(ConfigError): load_config('missing')
            finally:
                os.chdir(previous)

    def test_environment_switches_both_endpoints_model_and_storage(self):
        with patch.dict(os.environ, {'ARIADNE_MODEL_URL': 'https://other-model.test/v1',
              'ARIADNE_MODEL_NAME': 'replacement-model', 'ARIADNE_SPARQL_URL': 'https://other-source.test/sparql',
              'ARIADNE_SOURCE_ID': 'other', 'ARIADNE_SOURCE_VIEW': 'private',
              'ARIADNE_SOURCE_REVISION': 'release-2', 'ARIADNE_PORT': '9001', 'ARIADNE_BIND_HOST': '0.0.0.0',
              'ARIADNE_RETENTION_SECONDS': '600', 'ARIADNE_SPARQL_SKILL': 'false'}):
            config = load_config(self.profile); runtime = make_runtime(config)
        self.assertEqual(runtime.provider.url, 'https://other-model.test/v1/chat/completions')
        self.assertEqual(runtime.provider.model, 'replacement-model')
        self.assertEqual(runtime.source.endpoint, 'https://other-source.test/sparql')
        self.assertEqual(runtime.source.view.source, 'other')
        self.assertEqual(runtime.source.view.view, 'private')
        self.assertEqual(runtime.source.source_revision, 'release-2')
        self.assertEqual(runtime.sparql_skill, '')
        self.assertEqual((config.port, config.retention_seconds), (9001, 600))

    def test_invalid_environment_types_and_urls_are_config_errors(self):
        variants = [('ARIADNE_PORT', 'true'), ('ARIADNE_SPARQL_SKILL', '1'),
                    ('ARIADNE_MODEL_URL', 'http://user:secret@host/v1'),
                    ('ARIADNE_SPARQL_URL', 'http://host/sparql?token=secret'),
                    ('ARIADNE_MODEL_URL', 'http://host:bad/v1'),
                    ('ARIADNE_SPARQL_URL', 'http://host/sparql\n'), ('ARIADNE_BIND_HOST', '::1'),
                    ('ARIADNE_SPARQL_PROXY', 'https://127.0.0.1:1055'), ('ARIADNE_SPARQL_PROXY', 'socks5://127.0.0.1:1055'),
                    ('ARIADNE_SPARQL_PROXY', 'http://user:secret@127.0.0.1:1055'),
                    ('ARIADNE_SPARQL_PROXY', 'http://127.0.0.1'), ('ARIADNE_SPARQL_PROXY', 'http://127.0.0.1:1055/path')]
        for key, value in variants:
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                with self.assertRaises(ConfigError): load_config(self.profile)

    def test_secret_references_missing_secret_and_no_disclosure(self):
        with patch.dict(os.environ, {'ARIADNE_MODEL_SECRET_ENV': 'TEST_MODEL_KEY'}):
            with self.assertRaises(ConfigError): load_config(self.profile)
            with patch.dict(os.environ, {'TEST_MODEL_KEY': 'sensitive-model-key-123456'}):
                config = load_config(self.profile)
                self.assertNotIn('sensitive-model-key-123456', config.model_dump_json())
                result, runtime, call, _ = self.diagnostic()
                self.assertTrue(result['ok'], result)
                self.assertEqual(call.call_args.args[0].get_header('Authorization'), 'Bearer sensitive-model-key-123456')
                self.assertNotIn('sensitive-model-key-123456', json.dumps(result))
            # Inspect decoded values: JSON escaping must not hide an embedded secret.
            with patch.dict(os.environ, {'TEST_MODEL_KEY': 'sensitive-"quoted-key',
                                         'ARIADNE_MODEL_NAME': 'sensitive-"quoted-key'}):
                with self.assertRaises(ConfigError) as caught:
                    load_config(self.profile)
                self.assertNotIn('sensitive-', str(caught.exception))

    def test_both_output_boundaries_reject_echo_of_either_secret(self):
        env = {'ARIADNE_MODEL_SECRET_ENV': 'TEST_MODEL_KEY', 'TEST_MODEL_KEY': 'sensitive-model-key-123456',
               'ARIADNE_SPARQL_SECRET_ENV': 'TEST_SOURCE_KEY', 'TEST_SOURCE_KEY': 'sensitive-source-key-123456'}
        with patch.dict(os.environ, env):
            for secret in (env['TEST_MODEL_KEY'], env['TEST_SOURCE_KEY']):
                result, _, _, _ = self.diagnostic(model=model_response(secret), sparql=Response({'head': {}, 'boolean': False, 'secret': secret}))
                self.assertFalse(result['ok'])
                self.assertNotIn(secret, json.dumps(result))

    def test_separation_rejects_overlap_in_either_direction_and_resources(self):
        for path in ('knowledge', 'knowledge/asks', '.'):
            with patch.dict(os.environ, {'ARIADNE_ARTIFACT_DIR': path}):
                with self.assertRaises(ConfigError): load_config(self.profile)
        with patch.dict(os.environ, {'ARIADNE_KNOWLEDGE_DIR': 'query-artifacts/nested'}):
            with self.assertRaises(ConfigError): load_config(self.profile)
        with patch.dict(os.environ, {'ARIADNE_MAPPINGS': 'query-artifacts/mappings.json'}):
            with self.assertRaises(ConfigError): load_config(self.profile)

    def test_source_mapping_mismatch_fails_before_any_network(self):
        self.mapped()
        with patch.dict(os.environ, {'ARIADNE_SOURCE_ID': 'different'}):
            result = preflight(self.profile)
        self.assertFalse(result['ok'])
        self.assertEqual(result['checks'][-1]['check'], 'source_profile')
        self.assertIn('mismatch', result['checks'][-1]['message'])

    def test_preflight_success_constant_probe_resource_and_write_checks(self):
        result, runtime, model_call, source_call = self.diagnostic()
        self.assertTrue(result['ok'], result)
        self.assertEqual((runtime.provider.call_count, runtime.source.query_count), (1, 1))
        request = source_call.call_args.args[0]
        self.assertEqual(request.full_url, 'http://sparql.test:8890/sparql/')
        self.assertEqual(request.method, 'POST')
        params = parse_qs(request.data.decode())
        self.assertEqual(set(params), {'query'})
        self.assertTrue(params['query'][0].startswith('ASK WHERE'))
        self.assertNotIn('?s', params['query'][0])
        self.assertNotIn('SERVICE', params['query'][0])
        self.assertTrue((self.base / 'knowledge' / 'knowledge.sqlite').is_file())
        self.assertEqual(list((self.base / 'query-artifacts').iterdir()), [])

    def test_model_unreachable_sparql_check_still_runs(self):
        result, _, _, source_call = self.diagnostic(model=URLError('secret-detail-never-printed'))
        self.assertEqual(source_call.call_count, 1)
        checks = {c['check']: c for c in result['checks']}
        self.assertEqual(checks['model_reachability']['status'], 'failed')
        self.assertEqual(checks['model_contract']['status'], 'skipped')
        self.assertEqual(checks['sparql_probe']['status'], 'passed')
        self.assertNotIn('secret-detail', json.dumps(result))

    def test_model_protocol_failures_are_distinct_from_unreachable(self):
        for response in (Response(b'not JSON'), model_response(None), Response(b'{}', status=401),
                         model_response(''), Response(b'x' * 65537), Response(b'{}', encoding='gzip')):
            with self.subTest(response=response):
                result, _, _, _ = self.diagnostic(model=response)
                checks = {c['check']: c for c in result['checks']}
                self.assertEqual(checks['model_reachability']['status'], 'passed')
                self.assertEqual(checks['model_contract']['status'], 'failed')

    def test_source_unreachable_is_distinct_and_filesystem_check_runs(self):
        result, _, model_call, _ = self.diagnostic(sparql=URLError('private-body'))
        checks = {c['check']: c for c in result['checks']}
        self.assertEqual(model_call.call_count, 1)
        self.assertEqual(checks['sparql_reachability']['status'], 'failed')
        self.assertEqual(checks['sparql_probe']['status'], 'skipped')
        self.assertEqual(checks['filesystem']['status'], 'passed')
        self.assertNotIn('private-body', json.dumps(result))

    def test_sparql_probe_and_http_protocol_failures(self):
        responses = [Response({'head': {}, 'boolean': True}), Response({'head': {}, 'boolean': 0}),
                     Response(b'bad'), Response({'head': {}, 'boolean': False}, mime='text/html'),
                     Response(b'{}', status=403), Response(b'{}', encoding='gzip'), Response(b'x' * 1048577)]
        for response in responses:
            with self.subTest(response=response):
                result, _, _, _ = self.diagnostic(sparql=response)
                checks = {c['check']: c for c in result['checks']}
                self.assertEqual(checks['sparql_reachability']['status'], 'passed')
                self.assertEqual(checks['sparql_probe']['status'], 'failed')

    def test_permission_errors_including_sqlite_are_reported(self):
        for error in (PermissionError('SECRET-detail'), sqlite3.OperationalError('SECRET-detail')):
            result, _, _, _ = self.diagnostic(filesystem=error)
            checks = {c['check']: c for c in result['checks']}
            self.assertEqual(checks['filesystem']['status'], 'failed')
            self.assertEqual(checks['sparql_probe']['status'], 'passed')
            self.assertNotIn('SECRET-detail', json.dumps(result))

    def test_disabled_skill_still_checks_packaged_resource(self):
        with patch.dict(os.environ, {'ARIADNE_SPARQL_SKILL': 'false'}):
            result, runtime, _, _ = self.diagnostic()
        self.assertEqual(runtime.sparql_skill, '')
        self.assertEqual(result['checks'][-1]['check'], 'packaged_resource')
        self.assertTrue(result['ok'])

    def test_standard_sparql_head_links_do_not_change_semantics(self):
        result, _, _, _ = self.diagnostic(sparql=Response({'head': {'link': ['urn:metadata'], 'vars': []}, 'boolean': False}))
        self.assertTrue(result['ok'])
        result, _, _, _ = self.diagnostic(sparql=Response({'head': {'link': [True]}, 'boolean': False}))
        self.assertFalse(result['ok'])

    def test_http_ask_retains_exact_query_response_and_independent_expected_answer(self):
        self.mapped()
        runtime = make_runtime(load_config(self.profile))
        def sparql_response(request, **kwargs):
            query = parse_qs(request.data.decode())['query'][0]
            raw = json.loads(graph().query(query).serialize(format='json'))
            raw['head']['link'] = []
            return Response(raw, mime='application/sparql-results+json')
        with patch.object(runtime.provider._opener, 'open', return_value=model_response(wrap(proposal(direct(), DIRECT)))), \
             patch.object(runtime.source._opener, 'open', side_effect=sparql_response) as dispatch:
            result = runtime.ask(DIRECT)
        self.assertEqual(result['status'], 'complete', result)
        expected = evaluate(parse_intent(json.dumps(proposal(direct(), DIRECT))), load_fixture())
        self.assertEqual({row[0]['key'] for row in result['answer']['values']}, {row[0][2] for row in expected})
        self.assertEqual((runtime.provider.call_count, runtime.source.query_count), (1, 1))
        query = runtime.artifact(result['run_id'], 'query.rq').decode().strip()
        self.assertEqual(query, parse_qs(dispatch.call_args.args[0].data.decode())['query'][0])
        store = EvidenceStore(runtime.root / result['run_id'] / 'evidence.sqlite', read_only=True)
        try:
            receipt = store.inspect(runtime.inspect(result['run_id'])['receipt_id'])
            self.assertEqual(receipt['source']['kind'], 'sparql-http')
            self.assertIsNone(receipt['source']['revision'])
            self.assertEqual(receipt['engine']['name'], 'sparql-http')
            self.assertEqual(runtime.artifact(result['run_id'], 'response.json').decode(), receipt['raw_result'])
        finally: store.close()

    def test_model_output_cannot_change_endpoints_scope_or_configuration(self):
        self.mapped()
        runtime = make_runtime(load_config(self.profile))
        base = proposal(direct(), DIRECT)
        variants = [dict(base, **{field: 'https://attacker.invalid'}) for field in (
            'endpoint', 'model_endpoint', 'configuration', 'sparql', 'capabilities', 'file')]
        variants.append(dict(base, view={'source': 'other', 'view': 'private'}))
        with patch.object(runtime.source._opener, 'open', side_effect=AssertionError('No dispatch')):
            for data in variants:
                with patch.object(runtime.provider._opener, 'open', return_value=model_response(wrap(data))):
                    self.assertEqual(runtime.ask(DIRECT)['status'], 'invalid_proposal')
        self.assertEqual(runtime.source.query_count, 0)
        self.assertEqual(runtime.source.endpoint, 'http://sparql.test:8890/sparql/')
        self.assertEqual(runtime.provider.url, 'http://model.test:8080/v1/chat/completions')
        self.assertFalse(runtime.root.exists())

    def test_compiled_request_and_registration_tamper_fail_before_http(self):
        self.mapped(); runtime = make_runtime(load_config(self.profile))
        plan, issue = runtime._ground(parse_intent(json.dumps(proposal(direct(), DIRECT))), lambda state: None, 'a' * 32)
        self.assertIsNone(issue)
        request = runtime.source.prepare(plan)
        store = EvidenceStore(':memory:')
        try:
            for changed in ({'sparql': 'DROP ALL'}, {'max_bytes': 10000000},
                            {'source_sha256': 'forged'}):
                with self.assertRaises(ValueError): runtime.source.execute(request.model_copy(update=changed), store)
            runtime.source.endpoint = 'https://other.invalid/sparql'
            with self.assertRaisesRegex(ValueError, 'changed'): runtime.source.execute(request, store)
        finally: store.close()
        self.assertEqual(runtime.source.query_count, 0)

    def test_http_probes_cannot_be_activated_or_assumed_cost_bounded(self):
        self.mapped(); runtime = make_runtime(load_config(self.profile))
        with patch.object(runtime.source._opener, 'open', side_effect=AssertionError('No remote recon')):
            result = runtime.explore(('contextual_link',))
        self.assertEqual(result['status'], 'unresolved')
        self.assertEqual(runtime.source.query_count, 0)
        store = EvidenceStore(runtime.knowledge_path, read_only=True)
        try: self.assertEqual(store.interpretations(), ())
        finally: store.close()
        with self.assertRaisesRegex(ValueError, 'unqualified'): _ = runtime.source.triple_count

    def test_fixed_default_graph_and_secrets_are_not_model_selected(self):
        self.profile.write_text(self.profile.read_text() + '\ndefault_graph = "urn:allowed:graph"\nsecret_env = "TEST_SOURCE_KEY"\n')
        with patch.dict(os.environ, {'TEST_SOURCE_KEY': 'secret-for-source-123456'}):
            result, runtime, _, call = self.diagnostic()
        self.assertTrue(result['ok'], result)
        request = call.call_args.args[0]
        self.assertEqual(parse_qs(request.data.decode())['default-graph-uri'], ['urn:allowed:graph'])
        self.assertEqual(request.get_header('Authorization'), 'Bearer secret-for-source-123456')
        self.assertNotIn('secret-for-source-123456', json.dumps(runtime.source._snapshot))

    def test_redirects_are_denied_and_no_fallback_occurs(self):
        error = HTTPError('https://secret.invalid', 302, 'SECRET-body', {}, io.BytesIO())
        result, runtime, model_call, source_call = self.diagnostic(model=error, sparql=error)
        self.assertFalse(result['ok'])
        self.assertEqual((model_call.call_count, source_call.call_count), (1, 1))
        self.assertNotIn('SECRET-body', json.dumps(result))
        redirect = next(h for h in runtime.source._opener.handlers if type(h).__name__ == '_NoRedirect')
        self.assertIsNone(redirect.redirect_request(None, None, None, None, None, None))

    def test_explicit_source_proxy_routes_only_sparql_and_ignores_proxy_environment(self):
        ambient = 'http://ambient.invalid:9'
        with patch.dict(os.environ, {'ARIADNE_SPARQL_PROXY': 'http://127.0.0.1:1055',
                                     'HTTP_PROXY': ambient, 'HTTPS_PROXY': ambient, 'NO_PROXY': '*'}):
            result, runtime, model_call, source_call = self.diagnostic()
        self.assertTrue(result['ok'])
        sparql, model = source_call.call_args.args[0], model_call.call_args.args[0]
        self.assertTrue(sparql.has_proxy())
        self.assertEqual((sparql.host, sparql.selector), ('127.0.0.1:1055', 'http://sparql.test:8890/sparql/'))
        self.assertFalse(model.has_proxy())
        self.assertEqual(model.host, 'model.test:8080')
        for opener in (runtime.source._opener, runtime.provider._opener):
            self.assertFalse(any(getattr(handler, 'proxies', None) for handler in opener.handlers))
        self.assertNotIn('127.0.0.1:1055', json.dumps(runtime.source._snapshot))

    def test_cli_check_failure_is_nonzero_and_does_not_print_secrets(self):
        from ariadne.__main__ import main
        with patch('sys.argv', ['ariadne', 'check', '--profile', str(self.base / 'missing.toml')]), patch('sys.stdout', new_callable=io.StringIO) as output:
            with self.assertRaises(SystemExit) as caught: main()
        self.assertEqual(caught.exception.code, 1)
        self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_serve_uses_configured_bind_and_stops_without_replay(self):
        class Server:
            def serve_forever(self): raise KeyboardInterrupt()
            def server_close(self): self.closed = True
        server = Server()
        with patch('ariadne.web.make_server', return_value=server) as make, patch('sys.stdout', new_callable=io.StringIO):
            serve(self.profile)
        self.assertEqual(make.call_args.kwargs, {'host': '127.0.0.1', 'port': 8765})
        self.assertTrue(server.closed)
        self.assertEqual(list((self.base / 'query-artifacts').iterdir()), [])

    def test_packaged_resource_failure_reported_independently(self):
        with patch('ariadne.deployment.files') as resource:
            resource.return_value.joinpath.return_value.read_text.side_effect = FileNotFoundError()
            result, _, model_call, source_call = self.diagnostic()
        self.assertEqual((model_call.call_count, source_call.call_count), (1, 1))
        self.assertEqual(result['checks'][-1]['status'], 'failed')
        self.assertEqual(result['checks'][-1]['check'], 'packaged_resource')

    def test_json_escaped_secret_response_cannot_enter_receipt(self):
        env = {'ARIADNE_SPARQL_SECRET_ENV': 'TEST_SOURCE_KEY', 'TEST_SOURCE_KEY': 'sensitive-source-key-123456'}
        body = b'{"head":{},"boolean":false,"echo":"\\u0073ensitive-source-key-123456"}'
        with patch.dict(os.environ, env):
            result, _, _, _ = self.diagnostic(sparql=Response(body))
        self.assertFalse(result['ok'])
        self.assertNotIn('sensitive-source-key-123456', json.dumps(result))

    def test_connection_descriptor_cannot_replace_snapshot_for_discovery(self):
        self.mapped(); runtime = make_runtime(load_config(self.profile))
        binding, seed, _ = runtime.candidates['contextual_link'][1]
        with self.assertRaisesRegex(ValueError, 'exceeds the authorized view'):  # Seed witnesses are local-only.
            runtime.source.prepare(runtime._probe(binding, seed))
        question = 'Constant ASK'
        origin = Origin(basis='stated', span=(0, len(question)))
        intent = Intent(version='0.1', question=question, view=runtime.source.view, signatures=(),
                        answer=Boolean(origin=origin, where=Compare(origin=origin, operator='eq',
                                       left=Literal(value=True), right=Literal(value=True))))
        request = runtime.source.prepare(GroundedPlan(intent=intent, relations=(), entities=(), basis='Test'))
        store = EvidenceStore(':memory:')
        try:
            with patch.object(runtime.source._opener, 'open', return_value=Response({'head': {}, 'boolean': True})):
                runtime.source.execute(request, store)
            self.assertTrue(store.inspect(request.id)['answer']['values'])
            with self.assertRaisesRegex(ValueError, 'qualified source snapshot'):
                store._record_path(runtime.source.view, binding, [request.id])
            self.assertEqual((store.findings(), store.interpretations()), ((), ()))
        finally: store.close()

    def test_ui_rejects_rebinding_and_cross_origin_requests(self):
        from ariadne.web import make_server
        runtime = make_runtime(load_config(self.profile))
        class Server:
            def __init__(self, address, handler): self.handler = handler
        with patch('ariadne.web.ThreadingHTTPServer', Server): server = make_server(runtime)
        for headers, expected in (({'Host': 'evil.invalid:8765'}, False),
                                  ({'Host': '127.0.0.1:8765', 'Origin': 'https://evil.invalid'}, False),
                                  ({'Host': '127.0.0.1:8765', 'Origin': 'http://127.0.0.1:8765'}, True)):
            handler = object.__new__(server.handler); handler.headers = headers
            self.assertEqual(handler._allowed_request(), expected)

    def test_successful_ask_artifacts_and_receipt_do_not_contain_credentials(self):
        self.mapped()
        env = {'ARIADNE_MODEL_SECRET_ENV': 'TEST_MODEL_KEY', 'TEST_MODEL_KEY': 'sensitive-model-key-123456',
               'ARIADNE_SPARQL_SECRET_ENV': 'TEST_SOURCE_KEY', 'TEST_SOURCE_KEY': 'sensitive-source-key-123456'}
        with patch.dict(os.environ, env): runtime = make_runtime(load_config(self.profile))
        def response(request, **kwargs):
            query = parse_qs(request.data.decode())['query'][0]
            return Response(graph().query(query).serialize(format='json'))
        with patch.object(runtime.provider._opener, 'open', return_value=model_response(wrap(proposal(direct(), DIRECT)))),              patch.object(runtime.source._opener, 'open', side_effect=response):
            result = runtime.ask(DIRECT)
        self.assertEqual(result['status'], 'complete')
        store = EvidenceStore(runtime.root / result['run_id'] / 'evidence.sqlite', read_only=True)
        try:
            contents = [json.dumps(result), json.dumps(runtime.inspect(result['run_id'])),
                        store.export(runtime.inspect(result['run_id'])['receipt_id'])]
            contents += [runtime.artifact(result['run_id'], name).decode() for name in result['files']]
            for key in ('TEST_MODEL_KEY', 'TEST_SOURCE_KEY'):
                self.assertTrue(all(env[key] not in content for content in contents))
        finally: store.close()


if __name__ == '__main__': unittest.main()
