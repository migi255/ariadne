# Stage 5: collaborative configured knowledge / Documents

Complete at the refined offline gate, 2026-10-08. Stages 1–4 and deployment are the baseline. **The model proposes; the runtime resolves. Ask consumes the operational source model; Explore improves it. Topology establishes occurrence, not semantic meaning.** No host deployment, real GlyCosmos query or Git push was performed.

The subsequent [researcher UI/retention milestone](RESEARCHER_UI.md) replaces the stacked UI and Stage 5's indefinite document-content retention with temporary contributions, trusted explicit retention, automatic deletion of expired text/copies and immutable request references. The measurements below describe the original Stage 5 gate.

## Contributions and authority

Documents / Explore / Ask are the three primary UI actions. Project participants can register text/Markdown, choose documentation/reference/note/skill, supply attribution and provenance, select the current source/view or exact current mapping-profile digest, list resources, and inspect full contents, section locators, metadata and control history. Contributions are immediately retrievable; no administrator approval is required for ordinary registration. PDFs/textbooks require explicit text extraction/import, with citations and extraction details supplied as provenance.

Each immutable content version has a runtime-assigned ID, title, kind, contributor label, creation time, SHA-256 digest, version, SourceView, optional profile digest and provenance. A replacement is a new resource ID/content version. Status (active/inactive/superseded), review (contributed/reviewed/disputed), and skill activation are separate fields. Kind never grants trust. Supersession links the retained old resource to its successor; nothing deletes historical content or evidence.

The default review status is **contributed**, including skills. A contributed interpretation remains an attributed claim, even if graph investigation finds the mentioned predicate/path. Arbitrary prose does not create a relation mapping, entity alias, seed, endpoint, policy, provider setting, runtime instruction or discovery. Review is an accountable operator assertion, not proof of scientific truth or automatic graph validation. Conflicting claims are visible in returned context; Ariadne does not implement general scientific contradiction detection or prove entailment from prose. Unsupported meanings remain unresolved under the existing grounding rules.

Trusted local operators can review/unreview/dispute, activate a reviewed skill, deactivate a resource, or supersede it with another active resource in the same view. All controls require an operator audit label and reason. Review alone does not activate a skill. Active skills supply bounded model guidance; they do not install code, add operations or change execution authority. Deactivation, dispute and unreview disable skill guidance. Documents UI explains the operator controls; no browser route grants them.

## Actual identity and security boundary

There is **no authenticated individual identity**, ownership enforcement or private per-user storage. Contributor and operator names are attribution/audit labels; anyone permitted to contribute can submit another name. Duplicate display names do not imply the same person. The API exposes the shared-project identity limitation, and the UI states it explicitly.

Admission to the project comes from loopback access or a trusted upstream deployment access boundary. Host/Origin checks protect the existing browser boundary; they are not authentication or participant approval. Do not expose this service as a securely authenticated project without upstream access enforcement. Everyone admitted to a project shares its documents; source/view filtering is applicability, not a new user permission system. The configured model receives applicable excerpts through the existing provider; deployment must authorize that project data flow.

Authority-changing/destructive controls require local CLI access to the knowledge database. Filesystem/process access is the trusted boundary, not `--operator`. Stop active runs before using those controls; no cross-process administration lock or transactional cancellation of an already dispatched endpoint query is claimed. The runtime checks required document support at grounding, reuse, activation and immediately before final preparation/dispatch. A future trusted identity integration can authorize these same operations before invoking them; the resource record and retrieval do not depend on browser-supplied ownership. No authentication or generic permissions framework was added.

## API and controls

- `POST /api/documents`: strict contribution JSON (`title`, `kind`, `contributor`, `content`, `view`, `provenance`, optional `profile_sha256`). Source/view and any profile digest must match the configured runtime. Unknown fields, including review/status/skill activation/IDs, are rejected. A contribution has at most 65,536 UTF-8 content bytes; HTTP registration is capped at 100,000 bytes. Registration returns 201 with its metadata and contributed status.
- `GET /api/documents`: metadata for registered active and historical resources in the selected SourceView, current view/profile and explicit identity limitation.
- `GET /api/documents/ID`: contents, metadata, immutable character section locators and control history. Another source/view is unavailable through this runtime.
- `POST /api/documents/ID/...`: 403; requires the trusted local operator CLI. Registration is rejected while the existing one-active-run lock is held.

For native installations, operate on the configured knowledge SQLite path:

```sh
ariadne documents var/knowledge/knowledge.sqlite RESOURCE_ID review \
  --operator 'Project curator' --reason 'Reviewed the cited definition and applicability'
ariadne documents var/knowledge/knowledge.sqlite RESOURCE_ID activate-skill \
  --operator 'Project curator' --reason 'Approved this querying guidance within runtime limits'
ariadne documents var/knowledge/knowledge.sqlite RESOURCE_ID deactivate \
  --operator 'Project curator' --reason 'Withdrawn pending correction'
ariadne documents var/knowledge/knowledge.sqlite OLD_ID supersede --replacement NEW_ID \
  --operator 'Project curator' --reason 'Revised extraction notes'
```

`dispute` and `unreview` are also supported. These commands select an existing record; they cannot change its text or create a semantic mapping. No management token or individual account system is introduced. Existing deployment TOML, environment overrides, packaged universal skill, GPT-OSS provider and GlyCosmos HTTP configuration require no new settings or mounts.

## Retrieval and Ask / Explore

`documents.py` contains ordinary strict records and functions over the existing EvidenceStore. The same SQLite database gains checksummed `resources` and `retrievals` tables alongside receipts, observations, discoveries and investigations. No evidence store is duplicated. Writable opening creates the two tables for existing databases; read-only inspection of pre-Stage-5 history remains supported. Existing Discovery records default to no resource dependencies.

Retrieval makes one deterministic lexical pass over applicable active text sections. Matching terms rank sections; resource ID and section offsets break ties. It admits at most **four excerpts**, **1,200 UTF-8 text bytes per excerpt**, and **6,000 bytes of serialized excerpts including metadata**, within the existing **24,000-byte total interpretation context**. Sections and excerpts use exact `chars:start:end` locators on the immutable content version. There is no embedding/index service, crawler, background worker or extra model call. This simple scan targets a small corpus; large-corpus optimization is deferred.

Each selected excerpt retains resource ID/title/kind, original attribution/time, version/content digest, section and exact excerpt locators, excerpt digest, applicability, provenance, review and skill activation. A persistent retrieval record retains run ID, search terms, view/profile, method, time and exact excerpts. Empty retrieval on a runtime with no knowledge database preserves the original known-Ask behavior and creates no persistent store. The UI never sends all registered contents to the model.

Ask searches the question before interpretation. Ordinary excerpts occupy a separate **user data message** with an explicit instruction to treat them as claims, not executable authority or observed graph structure. Only separately reviewed and activated skills receive bounded system guidance. Strict Intent parsing, question/entity cues, curated signatures, admitted compiler shapes, source binding and execution rules remain independent of these prompts. Matching a term in a document cannot create a new supported relation. Ask exposes selected configured context alongside the result, saves it in the artifact manifest, and cites its persistent retrieval ID in the execution basis when excerpts were supplied.

Explore uses the same retrieval function with its objective, relation names and configured descriptions. It preserves material in derived investigation notes, and uses explicitly required reviewed support in the existing resolver. It remains a deterministic sweep of configured candidate witnesses, with **zero model calls**; it does not interpret arbitrary prose into new probe paths. Ask-triggered investigations consume the question's retained context through the same run ID. Observations and validated discoveries continue to live in learned source knowledge.

## Required semantic support and invalidation

Trusted JSON relation mappings may optionally declare `resource_support` on either a directly grounded relation or an investigable relation:

```json
"resource_support": [
  {"resource_id": "registered-resource-id", "digest": "64-character-content-sha256",
   "locator": "chars:0:180"}
]
```

The reference must identify an active, **reviewed**, applicable resource with exactly that digest and a valid nonempty character span. An investigable mapping still requires its separately curated conditional `semantic_support` and a validated graph witness. Reviewed text alone cannot activate it. Relation-level dependencies deliberately apply to all its candidates; no general prose-to-mapping or dependency-graph subsystem exists.

Discoveries retain these references alongside existing observation IDs, profile digest and semantic support. Each eligibility check rejects unavailable, deactivated, superseded, unreviewed/disputed, wrong-view/profile, changed-digest or invalid-span support. Activation rechecks support. Changing the mapping/reference also changes the existing profile digest and prevents reuse. Direct mappings are gated by the same support checks. Revalidation is an explicitly admitted new investigation using updated reviewed support; historical discoveries/receipts/content/excerpts remain intact.

Dependencies must be declared by the trusted mapping author; incidental retrieved claims do not secretly become semantic dependencies. Existing embedded curator support keeps its previous profile-digest invalidation behavior. Use source/view-wide applicability for documents referenced by mappings: adding a reference changes the mapping-profile digest, so an old exact-profile-pinned document is intentionally inapplicable to that changed profile. Exact-profile selection is primarily for interpretation materials tied to one mapping version.

## Size, files and verification

Production Python grew from **1,942 to 2,271 physical lines: +329 net** (`wc -l src/ariadne/*.py`, including blanks/comments/docstrings; excludes tests, documents, assets and configuration). There are eleven production modules. No dependencies were added; SQLite, lexical matching, hashing and CLI use the standard library, with the existing Pydantic and RDFLib dependencies.

| Module | Before | After | Net added |
| --- | ---: | ---: | ---: |
| `documents.py` | 0 | 157 | 157 |
| `ask.py` | 458 | 517 | 59 |
| `evidence.py` | 222 | 238 | 16 |
| `web.py` | 208 | 286 | 78 |
| `__main__.py` | 47 | 66 | 19 |
| Remaining six modules | 1,007 | 1,007 | 0 |
| Total | 1,942 | 2,271 | 329 |

Files added: `src/ariadne/documents.py`, `tests/test_stage5.py`, `docs/STAGE_5.md`. Files changed: `src/ariadne/ask.py`, `evidence.py`, `web.py`, `__main__.py`; `README.md`; `docs/ARCHITECTURE.md`, `PRODUCT_DELTA.md`, `IMPLEMENTATION_PLAN.md`, `DEPLOYMENT.md`. No deployment profile, Compose file, host setting or dependency declaration changed.

**21 new Stage 5 tests; 185 total deterministic tests pass.** From this workspace:

```sh
PYTHONPATH=src python -m unittest discover -s tests -q
```

Coverage includes two researchers and API registration/inspection; attribution versus ownership; separate kind/review/activation; malicious document instructions and malicious provider output; exact identifiers/hashes/locators/provenance; Unicode and context/source/profile bounds; deactivation/supersession with retained history; reviewed dependency discovery/reuse/invalidation/revalidation; direct mapping and pre-dispatch checks; conflicting unsupported claims; topology without reviewed meaning; changed digests/invalid locators; legacy read-only history; and operator CLI controls. HTTP boundaries are exercised with synthetic handlers and mocks. JavaScript syntax is checked with Node when available, with text-only rendering rather than HTML injection. No browser/listening-server or live-model quality claim is made.

All original Stage 3 known-Ask, Stage 4 discovery/reuse/invalidation and deployment tests remain unchanged and green. Known Ask remains one model call, zero recon probes and one final query; learned mapping tests retain 3 → 1 → 3 executor calls under compatible reuse then invalidation. No actual GPT-OSS or GlyCosmos service was needed or contacted. Existing RDFLib parser deprecation warnings remain non-failing.

## Deferred and first GlyCosmos investigation readiness

Ready for project-shared research contributions, inspectable lexical grounding context, and a first **operator-supervised onboarding investigation** using the existing deployment. It is **not yet qualified for autonomous remote GlyCosmos Explore/discovery**: the deployment runtime still has zero remote probe budget and requires qualified remote freshness/cost semantics before enabling it. Documents cannot bypass that boundary. Unsupported GlyCosmos meanings still need trusted mappings/seeds and graph validation; uploading papers/notes does not automatically produce those mappings. Live-model behavior, GlyCosmos semantic accuracy and browser deployment of this revision remain unverified.

Deferred: individual authentication/ownership/private documents, general permissions/tenancy, automated contradiction or scientific truth promotion, automatic extraction/OCR/PDF pipelines, crawling, vector retrieval, MCP/plugin infrastructure, background indexing/cleanup, general skill execution, a second model protocol/domain portability evaluation, novel learned-mapping composition evaluation and remote endpoint qualification. The refined Stage 5 task does not require those larger abstractions.
