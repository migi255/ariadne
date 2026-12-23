# Researcher UI and temporary document retention

Implemented on the Stage 5 baseline, 2026-10-08. Ask consumes the operational source model; Explore improves it through the existing bounded resolver. No model/provider, semantic IR, compiler, source configuration or admission boundary was replaced. No host was deployed or modified, and no Git push occurred.

## Interface

The packaged vanilla HTML/CSS/JavaScript interface now has three distinct workspaces: **Ask**, **Explore**, and **Documents**. Navigation uses accessible tabs, keyboard arrow/Home/End navigation and URL fragments. A centered 800-pixel workspace, restrained system typography, subtle surfaces, consistent radii and generous spacing replace the vertically stacked forms. The layout adapts to narrow screens without a frontend build or framework.

Ask has a multiline question composer, removable document chips, keyboard submission, an eligible-document autocomplete, progress, clear errors, a traceable answer, collapsed SPARQL/evidence/document context, and artifact downloads. Runtime `Interpreting` is displayed as “Interpreting · calling model”; `Querying endpoint` is displayed as “Executing SPARQL”. Investigation, validation, answering, clarification, failure and expiration remain visible. No token rates or unsupported model lifecycle events are invented.

Explore explains its configured seed/path-witness scope, lists actual configured investigable relations, and preserves multi-relation selection, progress, reports and notes downloads. It is disabled when configured probe/round budgets are zero, including the existing remote deployment. There is no natural-language autonomous remote Explore composer. The reference utility is shared with configured Explore's API, leaving a future objective composer independent of endpoint qualification.

Documents searches title/contributor and filters kind/review status. Resource rows distinguish temporary expiration, operator retention and review; inspection shows full text, applicability, provenance, IDs, digest and version. Registration uses a native dialog with labelled text/Markdown fields and explicit temporary-storage guidance. Browser routes expose no operator authority controls.

Theme defaults to **System**, follows OS preference changes, and allows immediate light/dark/system switching with local browser preference storage. Theme and workspace selection never enter scientific requests or run state. Focus styles, reduced-motion support, labelled controls, live status/alert messages, native dialog behavior and text-only data rendering remain lightweight.

## Exact reference API

Typing `@` opens an autocomplete of currently eligible resources in the actual configured source/view/profile. It filters titles/contributors, shows title/kind/contributor/review and an ID suffix, excludes inactive/inapplicable/expired resources, and supports arrows, Enter, Escape and mouse selection. Selecting a resource removes the inline mention and creates a removable chip. Identical titles remain distinguishable by metadata and immutable ID suffixes. Chip removal changes only the exact request reference, not the registered resource.

`POST /api/ask` retains the existing question-only contract and optionally accepts:

```json
{
  "question": "Which glycans have recorded human associations?",
  "document_references": [
    {"resource_id": "32-character-resource-id", "digest": "64-character-content-sha256", "version": 1}
  ]
}
```

At most four distinct references are allowed. No title, contributor name, endpoint, review or retention property is accepted as reference identity. The server validates schema, existence, version/digest, active state, expiration and source/view/profile applicability before starting a run. Runtime retrieval checks again. Unknown/mismatched/expired/inapplicable references fail explicitly; no same-title substitution occurs.

Explicit resources receive first priority, in request order, with one bounded section excerpt per resource even without a lexical hit. Automatic lexical retrieval fills remaining space; question-only requests continue to work. Four excerpts, 1,200 excerpt text bytes, 6,000 serialized context bytes and the 24,000-byte total interpretation budget remain enforced. If a requested document cannot fit, the run reports its exact ID and the budget problem rather than quietly dropping it. A requested excerpt is not the full document and gains no semantic authority from explicit attachment.

`POST /api/explore` accepts the same optional reference array alongside the existing `relations` array. It still requires configured relation names and the existing source/budget rules; no objective-driven or remote capability is enabled. `GET /api/documents` adds eligibility, retention/expiration metadata and current configured Explore availability. A deleted/expired resource inspection returns 410; invalid Ask references return 400 or an `invalid_reference` run result if a later bounded-retrieval check fails.

## Retention and deletion

All new ordinary registrations, regardless of contributor label or kind, are **temporary by default**. Their eligibility expires **23 hours 55 minutes after registration**. This reserves five minutes for physical cleanup inside the required 24-hour window rather than starting cleanup only after 24 hours. Exact expiration times are displayed in the browser's timezone and returned as UTC timestamps. Review or skill activation does not retain a resource.

The service runs overdue cleanup before accepting requests and an in-process maintenance thread every 30 seconds while serving. It needs no cron, worker service, queue or routine administrator action. Retrieval, inspection, reference validation, notes, run responses and artifact reads enforce expiration immediately, even before the next maintenance pass.

Cleanup:

- Replaces expired resource content and user-supplied metadata/history with a minimal tombstone: ID, digest, version, expiration, deletion time and event.
- Removes expired copied excerpt text/provenance/title/attribution from retrieval history and clears the affected search terms. Only non-content references remain for deleted excerpts.
- Deletes entire completed Ask artifact directories whose document context expired or disappeared, so manifests and any derived copies cannot resurface. This may shorten an answer's usual download lifetime.
- Clears affected cached server run results; requests before that pass also receive an expiration result rather than cached text. The UI refreshes document metadata and clears expired displayed context/inspection.
- Preserves graph observations, execution receipts and learned discoveries in persistent knowledge. Required document support becomes ineligible through the existing dependency checks; graph evidence is not indiscriminately deleted.

An in-flight request may already have sent an eligible excerpt to the configured provider. That cannot be recalled. If it expires during a model call, execution does not proceed. If it expires during SPARQL execution, graph execution can finish, but no document-containing result/artifact manifest is published. Cleanup skips incomplete run directories without manifests; completed artifact deletion and publication use an artifact lock. Operator controls and resource cleanup use SQLite write transactions to serialize retention against deletion and prevent stale resurrection. No endpoint-query cancellation guarantee is added.

Legacy Stage 5 records without retention metadata are temporary using their original creation time; neither their age nor previous review implicitly grants retention. Already overdue legacy text is purged on startup. This is a deliberate policy change from Stage 5's indefinite document-history retention. Export/reimport genuinely needed material through an explicit operator retention process before depending on this revision; expired resources cannot be resurrected by title or retained after deletion.

## Trusted local controls and limits

Only the local operator CLI can retain a resource. Filesystem/database access is the trust boundary; `--operator` is an audit label, not authenticated identity:

```sh
ariadne documents var/knowledge/knowledge.sqlite RESOURCE_ID retain \
  --operator 'Project curator' --reason 'Retain the reviewed project reference'
ariadne documents var/knowledge/knowledge.sqlite RESOURCE_ID release-retention \
  --operator 'Project curator' --reason 'Reference is no longer needed'
```

Retention does not imply review, semantic authority or skill activation. Those remain separate existing controls. Releasing retention restores the **original** registration deadline, not a fresh 24-hour lease; an older retained resource therefore becomes immediately ineligible and is cleaned automatically. This lets the operator recover capacity without directly editing SQLite. Existing review, unreview, dispute, skill activation, deactivation and supersession operations remain available. Stop active scientific runs before changing authority/support controls, as in Stage 5.

Fixed small-project limits apply to all undeleted resources, including inactive and operator-retained text: **128 resources**, **2 MiB of serialized resource records**, and **64 KiB UTF-8 content per resource**. At most **512 stored retrieval contexts containing currently temporary resources** can accumulate before expiration. This bounds automatically copied excerpt text to approximately 3 MiB in retrieval history and another 3 MiB in completed manifests, in addition to registry storage. Over-capacity requests fail clearly; they cannot grant retention or bypass the model budget. Deletion tombstones are capped at 4,096; older minimal audits may be discarded, and missing support still prevents reuse. General graph/query storage quotas remain outside this contribution policy.

## SQLite and filesystem effects

No database service or migration framework was added. Resources/retrievals remain checksummed JSON in the same SQLite store, with backward-compatible optional retention fields. Writable connections enable `secure_delete`, so replaced/deleted cells and freed pages do not indefinitely retain expired text. Cleanup compacts databases up to **32 MiB** with `VACUUM` when reclaimed pages or removed excerpt copies warrant it. Larger stores reuse erased free pages, avoiding unbounded compaction scratch space or blocking work in a graph-evidence database. If an existing database uses WAL, cleanup checkpoints and truncates it; busy maintenance is retried by the loop and logged without content. Expired reads remain denied throughout.

This policy removes Ariadne's active content and its automatic copies; it does not promise forensic erasure of SSD blocks, filesystem snapshots, backups, downloaded/browser-held copies, manually pasted independent questions/curated scientific assertions, or logs held by an external model provider. SQLite journal deletion, compaction and file unlinking are not secure storage-device erasure. Process suspension, filesystem errors or a persistently held external SQLite lock can delay physical maintenance; failures are logged and retried. There is no indefinite exemption for an active run or silently accessible expired context.

## Verification, size and compatibility

**25 new tests; 210 total tests pass** with scripted providers, synthetic RDF and fake clocks. They cover exact same-title references, automatic retrieval, budgets and rejection cases, temporary registration, retention/review separation, startup/background cleanup, expiration during model/SPARQL calls, artifact/cache/SQLite copy removal, WAL truncation, conservative large-store deletion, legacy migration, retained support and concurrent retention/cleanup. Original Stage 3–5 and deployment contracts remain green; the old UI-order assertion was updated for Ask / Explore / Documents.

```sh
PYTHONPATH=src python -m unittest discover -s tests -q
node tests/researcher_ui_checks.js src/ariadne/resources/researcher.html
```

The existing Node executable runs the actual shipped UI script against a minimal test DOM, verifying dark/light/system behavior, keyboard workspace navigation, duplicate-title autocomplete, keyboard/mouse selection, exact chip removal, request payloads, document filters, configured Explore submission, loading/error/success states and literal text rendering. Markup checks verify unique IDs, labelled controls, panels, alerts/focus/reduced-motion/responsive hooks; light/dark text palettes meet at least 4.5:1 contrast for the tested text/surface pairs. A dependency-free local wheel build verifies inclusion of the exact UI asset.

Following the final clarification, no Playwright, browser packages, frontend framework, manual screenshot review or other testing dependencies were installed or required. No browser is available in this workspace. **No rendered screenshots were captured or visually inspected**, so actual browser layout, platform fonts, native dialog behavior and screen-reader behavior remain unverified. The verification above is automated interaction, markup and theme/style checking, not browser rendering evidence.

Production Python: **2,271 → 2,476 physical lines (+205 net)**. The packaged HTML/CSS/JavaScript asset adds **282 lines**, for **2,758 combined production lines** under the existing physical-line convention. The old inline frontend was counted in Python; frontend asset lines are now reported separately rather than hidden from the total. Eleven Python modules remain. **No dependencies added**; package metadata changes only to include the HTML asset. Node checks are skipped when Node is absent.

Changed files: `src/ariadne/web.py`, `ask.py`, `documents.py`, `evidence.py`, `__main__.py`; new `src/ariadne/resources/researcher.html`; `pyproject.toml` package data; new `tests/test_researcher_ui.py` and `tests/researcher_ui_checks.js`; the UI-order assertion in `tests/test_stage5.py`; this report, README and deployment guidance.

Existing host TOML, environment variables, network/Compose files, ports, storage mounts, GPT-OSS provider and GlyCosmos HTTP settings remain compatible. No service or endpoint was contacted for testing. Identity remains shared-project and externally enforced: no individual authentication, private per-user documents, ownership restriction, general permissions, MCP, remote autonomous Explore or scientific truth promotion was added.
