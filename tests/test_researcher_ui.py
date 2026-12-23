"""Temporary storage and researcher references, using a deterministic clock."""
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from ariadne import documents
from ariadne.ask import AskRuntime
from ariadne.evidence import EvidenceStore
from ariadne.ir import SourceView
from ariadne.web import _PAGE, make_server
from examples import VIEW, direct
from grounding import graph
from ariadne.sparql import LocalSource
from test_stage3 import DIRECT, PROFILE, proposal, wrap
from test_stage4 import NAME, QUESTION, authored
from test_stage5 import CapturingProvider


class Clock:
    def __init__(self): self.value = datetime(2026, 1, 1, tzinfo=timezone.utc)
    def __call__(self): return self.value
    def expire(self): self.value += documents.TEMPORARY_LIFETIME


class ResearcherRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base, self.clock = Path(self.temp.name), Clock()
        self.path = self.base / 'knowledge.sqlite'
        self.store = EvidenceStore(self.path, clock=self.clock)
        self.addCleanup(self.store.close)
        self.source = LocalSource(VIEW, graph())
        self.config = json.loads(PROFILE.read_text())

    def register(self, **changes):
        data = dict(title='Scope notes', kind='note', contributor='Researcher', content='Human organism annotations.',
                    provenance='Synthetic extraction notes', view=VIEW)
        data.update(changes)
        return documents.register(self.store, documents.Contribution(**data))

    def reference(self, item):
        return documents.Reference(resource_id=item.id, digest=item.digest, version=item.version)

    def manage(self, item, action):
        return documents.manage(self.store, item.id, action=action, operator='Trusted local operator', reason='Synthetic policy test')

    def runtime(self, responses=None):
        profile = self.base / 'profile.json'
        profile.write_text(json.dumps(self.config))
        provider = CapturingProvider(responses or [wrap(proposal(direct(), DIRECT))])
        return AskRuntime(self.source, provider, profile, self.base / 'asks', knowledge_path=self.path, clock=self.clock), provider

    def server(self, runtime, server_type=None, **kwargs):
        class FakeServer:
            def __init__(self, address, handler): self.handler = handler
        with patch('ariadne.web.ThreadingHTTPServer', server_type or FakeServer):
            return make_server(runtime, **kwargs)

    def invoke(self, server, method, path, data=None):
        handler = object.__new__(server.handler)
        raw = json.dumps(data).encode() if data is not None else b''
        handler.path = path
        handler.headers = {'Host': 'localhost', 'Content-Type': 'application/json', 'Content-Length': str(len(raw))}
        handler.rfile, handler.wfile = io.BytesIO(raw), io.BytesIO()
        handler.send_response = lambda value: setattr(handler, 'status', value)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        getattr(handler, method)()
        return handler.status, json.loads(handler.wfile.getvalue())

    def wait_result(self, server, identifier):
        for _ in range(100):
            _, snapshot = self.invoke(server, 'do_GET', '/api/runs/' + identifier)
            if snapshot['result']: return snapshot
            time.sleep(.01)
        self.fail('Scripted run did not complete')

    def test_temporary_registration_is_under_24_hours_and_retention_is_separate(self):
        item = self.register(contributor='Administrator', kind='skill')
        self.assertFalse(item.retained)
        self.assertLess(datetime.fromisoformat(item.expires_at) - self.clock(), timedelta(hours=24))
        retained = self.manage(item, 'retain')
        self.assertTrue(retained.retained)
        self.assertIsNone(retained.expires_at)
        self.assertEqual(retained.review, 'contributed')
        self.assertFalse(retained.skill_active)
        self.clock.expire()
        documents.cleanup(self.store)
        self.assertEqual(documents.inspect(self.store, item.id).content, item.content)
        with self.assertRaises(ValueError): self.manage(item, 'activate-skill')

    def test_expiration_is_enforced_before_cleanup(self):
        item = self.register()
        self.clock.expire()
        self.assertEqual(documents.retrieve(self.store, 'Human', VIEW, 'a'*64), [])
        self.assertEqual(documents.registered(self.store), ())
        with self.assertRaisesRegex(documents.ReferenceError, 'expired'):
            documents.validate_references(self.store, (self.reference(item),), VIEW, 'a'*64)
        with self.assertRaisesRegex(documents.ReferenceError, 'expired'): self.manage(item, 'retain')

    def test_default_automatic_retrieval_still_supplies_attributed_context(self):
        item = self.register()
        runtime, provider = self.runtime()
        result = runtime.ask(DIRECT)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['configured_context'][0]['resource_id'], item.id)
        self.assertEqual((provider.call_count, self.source.query_count), (1, 1))

    def test_identical_titles_use_exact_id_and_explicit_priority_without_lexical_hit(self):
        first = self.register(title='Twin notes', content='Human candidate interpretation A.')
        second = self.register(title='Twin notes', content='Distinct material without lexical overlap.')
        runtime, _ = self.runtime()
        result = runtime.ask(DIRECT, document_references=(self.reference(second),))
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['configured_context'][0]['resource_id'], second.id)
        self.assertEqual(result['configured_context'][0]['digest'], second.digest)
        self.assertIn(first.id, {item['resource_id'] for item in result['configured_context']})

    def test_reference_budget_failure_is_clear_and_does_not_call_model(self):
        item = self.register(provenance='x'*1000, title='x'*200, contributor='x'*200, content='Human ' + 'x'*1000)
        with self.assertRaisesRegex(documents.ReferenceError, 'cannot fit'):
            documents.retrieve(self.store, 'Human', VIEW, 'a'*64, references=(self.reference(item),), max_bytes=500)
        runtime, provider = self.runtime()
        runtime.context, runtime.sparql_skill = 'x'*8000, 'x'*12000
        result = runtime.ask(DIRECT, document_references=(self.reference(item),))
        self.assertEqual(result['status'], 'invalid_reference')
        self.assertEqual((provider.call_count, self.source.query_count), (0, 0))

    def test_invalid_missing_expired_inactive_and_inapplicable_references_are_clear(self):
        item = self.register()
        wrong = documents.Reference(resource_id=item.id, digest='0'*64, version=1)
        hidden = self.register(view=SourceView(source='other', view='private'))
        pinned = self.register(profile_sha256='0'*64)
        for reference, expected in ((wrong, 'version/digest'), (self.reference(hidden), 'inapplicable'), (self.reference(pinned), 'inapplicable')):
            with self.assertRaisesRegex(documents.ReferenceError, expected):
                documents.validate_references(self.store, (reference,), VIEW, 'a'*64)
        missing = documents.Reference(resource_id='0'*32, digest='0'*64, version=1)
        with self.assertRaisesRegex(documents.ReferenceError, 'missing'):
            documents.validate_references(self.store, (missing,), VIEW, 'a'*64)
        self.manage(item, 'deactivate')
        with self.assertRaisesRegex(documents.ReferenceError, 'inactive'):
            documents.validate_references(self.store, (self.reference(item),), VIEW, 'a'*64)
        self.clock.expire()
        with self.assertRaisesRegex(documents.ReferenceError, 'expired'):
            documents.validate_references(self.store, (self.reference(item),), VIEW, 'a'*64)

    def test_duplicate_references_are_rejected(self):
        item = self.register()
        with self.assertRaisesRegex(documents.ReferenceError, 'distinct'):
            documents.retrieve(self.store, 'human', VIEW, 'a'*64, references=(self.reference(item),)*2)

    def test_cleanup_erases_text_copies_and_reclaims_sqlite_storage(self):
        marker = 'ONLY-TEMPORARY-SENTINEL'
        item = self.register(content='Human '+marker*2000)
        runtime, _ = self.runtime()
        result = runtime.ask(DIRECT)
        run_path = runtime.root / result['run_id']
        self.assertTrue(run_path.is_dir())
        self.assertIn(marker, self.store._read('retrievals', result['run_id'])['excerpts'][0]['text'])
        self.clock.expire()
        self.assertEqual(runtime.public_result(result)['status'], 'context_expired')
        with self.assertRaisesRegex(ValueError, 'expired'): runtime.artifact(result['run_id'], 'answer.txt')
        affected = runtime.cleanup_documents()
        self.assertIn(result['run_id'], affected)
        audit = self.store._read('resources', item.id)
        self.assertTrue(audit['deleted'])
        self.assertEqual(audit['digest'], item.digest)
        self.assertFalse({'content','title','provenance','history'} & audit.keys())
        self.assertNotIn(marker, json.dumps(self.store._read('retrievals', result['run_id'])))
        self.assertNotIn(marker.encode(), self.path.read_bytes())
        self.assertFalse(run_path.exists())
        self.assertEqual(self.store._db.execute('PRAGMA freelist_count').fetchone()[0], 0)

    def test_retention_after_retrieval_protects_existing_copies(self):
        item = self.register()
        runtime, _ = self.runtime()
        result = runtime.ask(DIRECT)
        self.manage(item, 'retain')
        self.clock.expire()
        runtime.cleanup_documents()
        self.assertEqual(runtime.public_result(result)['status'], 'complete')
        self.assertEqual(runtime.inspect(result['run_id'])['configured_context'][0]['text'], item.content)

    def test_release_retention_restores_original_deadline_without_granting_review(self):
        item = self.register()
        self.manage(item, 'retain')
        self.clock.expire()
        released = self.manage(item, 'release-retention')
        self.assertFalse(released.retained)
        self.assertEqual(released.expires_at, item.expires_at)
        self.assertEqual(released.review, 'contributed')
        documents.cleanup(self.store)
        self.assertTrue(self.store._read('resources', item.id)['deleted'])

    def test_wal_checkpoint_removes_stale_expired_text(self):
        self.store._db.execute('PRAGMA journal_mode=WAL')
        marker = 'WAL-TEMPORARY-TEXT-ONLY'
        self.register(content='Human ' + marker*1000)
        wal = Path(str(self.path) + '-wal')
        self.assertIn(marker.encode(), wal.read_bytes())
        runtime, _ = self.runtime()
        self.clock.expire()
        runtime.cleanup_documents()
        self.assertNotIn(marker.encode(), self.path.read_bytes())
        self.assertNotIn(marker.encode(), wal.read_bytes())

    def test_large_database_uses_secure_deletion_and_free_page_reuse(self):
        import ariadne.ask
        marker = 'SECURE-DELETE-TEMPORARY-ONLY'
        self.register(content=marker*1000)
        runtime, _ = self.runtime()
        self.clock.expire()
        with patch.object(ariadne.ask, 'MAX_COMPACT_BYTES', 1):
            runtime.cleanup_documents()
        self.assertNotIn(marker.encode(), self.path.read_bytes())

    def test_retention_and_cleanup_are_serialized_without_resurrection(self):
        from threading import Event, Thread, current_thread
        item = self.register()
        entered, release, cleaning = Event(), Event(), Event()
        errors = []
        inspect = documents.inspect
        def pause_retention(store, identifier):
            result = inspect(store, identifier)
            if current_thread().name == 'retain-test':
                entered.set()
                if not release.wait(2): raise RuntimeError('Retention test was not released')
            return result
        def retain():
            store = EvidenceStore(self.path, clock=self.clock)
            try: documents.manage(store, item.id, action='retain', operator='operator', reason='Keep support')
            except Exception as error: errors.append(error)
            finally: store.close()
        def cleanup():
            store = EvidenceStore(self.path, clock=self.clock)
            try:
                cleaning.set()
                documents.cleanup(store)
            except Exception as error: errors.append(error)
            finally: store.close()
        with patch.object(documents, 'inspect', side_effect=pause_retention):
            keeper = Thread(target=retain, name='retain-test'); keeper.start()
            self.assertTrue(entered.wait(2))
            self.clock.expire()
            cleaner = Thread(target=cleanup); cleaner.start()
            self.assertTrue(cleaning.wait(2))
            release.set(); keeper.join(2); cleaner.join(2)
        self.assertFalse(errors, errors)
        self.assertFalse(keeper.is_alive()); self.assertFalse(cleaner.is_alive())
        self.assertTrue(documents.inspect(self.store, item.id).retained)

    def test_expiration_during_model_call_prevents_execution_and_publication(self):
        item = self.register()
        runtime, provider = self.runtime()
        original = provider.propose
        def expire_then_propose(messages):
            self.clock.expire()
            runtime.cleanup_documents()
            return original(messages)
        with patch.object(provider, 'propose', side_effect=expire_then_propose):
            result = runtime.ask(DIRECT, document_references=(self.reference(item),))
        self.assertEqual(result['status'], 'context_expired')
        self.assertEqual(self.source.query_count, 0)
        self.assertFalse(runtime.root.exists())

    def test_cleanup_during_execution_preserves_active_run_safety(self):
        self.register()
        runtime, _ = self.runtime()
        execute = self.source.execute
        def execute_then_expire(*args):
            answer = execute(*args)
            self.clock.expire()
            runtime.cleanup_documents()  # Active run has no published context manifest yet.
            return answer
        with patch.object(self.source, 'execute', side_effect=execute_then_expire):
            result = runtime.ask(DIRECT)
        self.assertEqual(result['status'], 'context_expired')
        self.assertFalse((runtime.root / result['run_id']).exists())

    def test_deleted_semantic_support_invalidates_discovery_without_deleting_graph_evidence(self):
        item = self.register()
        self.manage(item, 'review')
        self.config['relations'][NAME]['resource_support'] = [{'resource_id':item.id, 'digest':item.digest,
                                                            'locator':f'chars:0:{len(item.content)}'}]
        runtime, _ = self.runtime([wrap(authored())])
        self.assertEqual(runtime.ask(QUESTION)['status'], 'complete')
        discovery = self.store.interpretations()[0]
        finding = self.store.finding(discovery.finding)
        self.clock.expire()
        runtime.cleanup_documents()
        self.assertIsNone(self.store.eligible_interpretation(runtime.signatures[NAME], self.source, runtime.profile_hash))
        self.assertEqual(self.store.interpretations()[0], discovery)
        self.assertEqual(self.store.finding(discovery.finding), finding)
        self.assertTrue(self.store.finding_status(finding.id, self.source).eligible)  # Graph evidence stays valid.

    def test_existing_legacy_resources_are_temporary_not_implicitly_retained(self):
        item = self.register()
        raw = item.model_dump(mode='json')
        raw.pop('retained'); raw.pop('expires_at')
        self.store._write(item.id, raw, table='resources')
        self.clock.expire()
        documents.cleanup(self.store)
        self.assertTrue(self.store._read('resources', item.id)['deleted'])

    def test_resource_and_copied_context_limits(self):
        with patch.object(documents, 'MAX_RESOURCES', 2):
            first = self.register()
            self.register()
            with self.assertRaisesRegex(ValueError, 'storage limit'): self.register()
            self.manage(first, 'deactivate')
            with self.assertRaisesRegex(ValueError, 'storage limit'): self.register()
        with patch.object(documents, 'MAX_RESOURCE_BYTES', 10):
            with self.assertRaisesRegex(ValueError, 'storage limit'): self.register()
        with patch.object(documents, 'MAX_TEMPORARY_CONTEXTS', 1):
            documents.record_retrieval(self.store, 'a'*32, 'Human', VIEW, 'a'*64)
            with self.assertRaisesRegex(documents.ReferenceError, 'storage is full'):
                documents.record_retrieval(self.store, 'b'*32, 'Human', VIEW, 'a'*64)
        self.clock.expire(); documents.cleanup(self.store)
        self.register()
        documents.record_retrieval(self.store, 'b'*32, 'Human', VIEW, 'a'*64)

    def test_deletion_audits_are_bounded_and_do_not_preserve_content(self):
        items = [self.register() for _ in range(3)]
        self.clock.expire()
        with patch.object(documents, 'MAX_DELETION_AUDITS', 2): documents.cleanup(self.store)
        count = self.store._db.execute('SELECT count(*) FROM resources').fetchone()[0]
        self.assertEqual(count, 2)
        with self.assertRaises(KeyError): self.store._read('resources', items[0].id)

    def test_overdue_cleanup_runs_on_service_startup(self):
        item = self.register()
        runtime, _ = self.runtime()
        self.clock.expire()
        self.server(runtime)
        self.assertTrue(self.store._read('resources', item.id)['deleted'])

    def test_cleanup_loop_runs_automatically_while_service_is_running(self):
        item = self.register()
        runtime, _ = self.runtime()
        parent = self
        class FakeServer:
            def __init__(self, address, handler): self.handler = handler
            def serve_forever(self, poll_interval):
                parent.clock.expire()
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    if parent.store._read('resources', item.id).get('deleted'): return
                    time.sleep(.005)
                parent.fail('Automatic cleanup did not run')
        server = self.server(runtime, FakeServer, cleanup_interval=.01)
        server.serve_forever()
        self.assertTrue(server._cleanup_stop.is_set())

    def test_api_reference_contract_validation_and_expired_run_cache(self):
        item = self.register(title='Twin notes')
        self.register(title='Twin notes')
        runtime, provider = self.runtime()
        server = self.server(runtime)
        reference = self.reference(item).model_dump()
        code, submitted = self.invoke(server, 'do_POST', '/api/ask', {'question':DIRECT, 'document_references':[reference]})
        self.assertEqual(code, 202)
        result = self.wait_result(server, submitted['run_id'])['result']
        self.assertEqual(result['configured_context'][0]['resource_id'], item.id)
        bad_bodies = ([{'title':'Twin notes'}], [{**reference, 'digest':'0'*64}], [{**reference, 'version':2}], [reference,reference])
        for references in bad_bodies:
            code, error = self.invoke(server, 'do_POST', '/api/ask', {'question':DIRECT, 'document_references':references})
            self.assertEqual(code, 400)
            self.assertIn('document', error['error'].casefold())
        self.clock.expire()
        code, error = self.invoke(server, 'do_POST', '/api/ask', {'question':DIRECT, 'document_references':[reference]})
        self.assertEqual(code, 400); self.assertIn('expired', error['error'])
        snapshot = self.wait_result(server, submitted['run_id'])
        self.assertEqual(snapshot['result']['status'], 'context_expired')
        self.assertNotIn('configured_context', snapshot['result'])
        server.cleanup_once()
        self.assertEqual(self.invoke(server, 'do_GET', '/api/documents/'+item.id)[0], 410)
        self.assertEqual(provider.call_count, 1)

    def test_browser_cannot_request_retention_or_authority(self):
        runtime, _ = self.runtime()
        server = self.server(runtime)
        payload=dict(title='x',kind='note',contributor='Administrator',content='x',provenance='x',view=VIEW.model_dump())
        for extra in ({'retained':True},{'expires_at':None},{'review':'reviewed'}):
            self.assertEqual(self.invoke(server,'do_POST','/api/documents',{**payload,**extra})[0],400)
        code,item=self.invoke(server,'do_POST','/api/documents',payload)
        self.assertEqual(code,201);self.assertFalse(item['retained']);self.assertEqual(item['review'],'contributed')
        self.assertEqual(self.invoke(server,'do_POST','/api/documents/'+item['id']+'/retain',{})[0],403)

    def test_ui_interactions_without_browser_dependencies(self):
        if not shutil.which('node'): self.skipTest('Node is unavailable; no dependency is installed')
        result = subprocess.run(['node',str(Path(__file__).with_name('researcher_ui_checks.js')),
                                 str(Path('src/ariadne/resources/researcher.html'))],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_theme_contrast_responsive_and_accessible_markup(self):
        from html.parser import HTMLParser
        import re
        class Parser(HTMLParser):
            def __init__(self): super().__init__(); self.elements=[]; self.controls=[]; self.label_depth=0
            def handle_starttag(self,tag,attrs):
                attributes=dict(attrs); self.elements.append((tag,attributes))
                if tag=='label': self.label_depth+=1
                if tag in ('input','select','textarea'): self.controls.append((attributes,self.label_depth>0))
            def handle_endtag(self,tag):
                if tag=='label': self.label_depth-=1
        parser=Parser();parser.feed(_PAGE)
        identifiers=[attrs['id'] for _,attrs in parser.elements if 'id' in attrs]
        self.assertEqual(len(identifiers),len(set(identifiers)))
        panels=[attrs for _,attrs in parser.elements if attrs.get('role')=='tabpanel']
        self.assertEqual(len(panels),3)
        self.assertTrue(all(panel['aria-labelledby'] in identifiers for panel in panels))
        labels={attrs['for'] for tag,attrs in parser.elements if tag=='label' and 'for' in attrs}
        self.assertTrue(all(wrapped or attrs.get('aria-label') or attrs.get('id') in labels for attrs,wrapped in parser.controls))
        self.assertIn('prefers-reduced-motion',_PAGE);self.assertIn('max-width:640px',_PAGE)
        self.assertIn('focus-visible',_PAGE);self.assertIn('Skip to workspace',_PAGE)
        self.assertNotIn('innerHTML',_PAGE);self.assertNotIn('<script src=',_PAGE)
        def luminance(color):
            value=color.lstrip('#'); value=''.join(char*2 for char in value) if len(value)==3 else value
            rgb=[int(value[index:index+2],16)/255 for index in (0,2,4)]
            linear=[part/12.92 if part<=.04045 else ((part+.055)/1.055)**2.4 for part in rgb]
            return sum(part*weight for part,weight in zip(linear,(.2126,.7152,.0722)))
        for block in re.findall(r':root(?:\[data-theme="dark"\])? \{([^}]+)\}',_PAGE)[:2]:
            colors=dict(re.findall(r'--([\w-]+):(#\w+)',block))
            for text,background in [('ink','bg'),('muted','bg'),('muted','soft'),('accent','accent-soft')]:
                values=sorted([luminance(colors[text]),luminance(colors[background])])
                self.assertGreaterEqual((values[1]+.05)/(values[0]+.05),4.5,(text,background,colors))
