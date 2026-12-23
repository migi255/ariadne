# Ariadne product-shape delta

> **Intent:** Ariadne's project intent is defined in the approved [project charter](PROJECT_CHARTER.md). This document is architecture and design. Where it conflicts with the charter, the conflict is listed in the charter's [open conflicts](PROJECT_CHARTER.md#5-open-conflicts-with-existing-documents); it is not resolved here.

Status: **product constraints, implemented in scoped form through the Stage 5 gate except where noted**: token-rate reporting (§5) is not implemented, and storage differs from the proposal as noted in §3. 2026-10-08. This document narrows the proposed [architecture](ARCHITECTURE.md) where its earlier storage, UI, or staging assumptions conflict. Stage reports identify implemented subsets and deferrals.

## 1. Revised user-visible conceptual model

Ariadne develops an inspectable, versioned **operational source model** to improve semantic grounding and query construction over time. **Ask consumes the operational source model. Explore improves it.** These are two explicitly started modes over one grounded runtime. Explore is bounded experimentation against a configured data source to reduce uncertainty and improve query-planning knowledge; it shows progress, evidence, validated discoveries and readable notes, rather than promising a complete schema inventory. Ask answers a natural-language question, investigating only when grounding is insufficient, and shows the answer alongside the exact executed SPARQL and raw/tabular results. Ask artifacts can be inspected and downloaded until their retention period expires. Ask and Explore are the two user-facing workflows. Under the [revised charter](PROJECT_CHARTER.md) (2026-10-12), Explore's evidence-backed structural learning is central and Ask is its focused consumer and proving ground. **Documents** is a supporting capability, not a third core scientific workflow: it registers material available to either mode, and material leaves through expiry or trusted operator controls. The UI presents these three workspaces; settings for endpoint, model, limits, and storage are administration, not another workflow.

The model still proposes meaning and hypotheses. Ariadne resolves them against evidence, admits supported plans, executes them, and validates results. A document or recon note never proves what the populated graph contains. The UI must make uncertainty, unsupported requests, and partial exploration visible.

Keep **universal competence**, **configured knowledge** and **learned source knowledge** distinguishable and independently replaceable, with dependencies preserved. The universal operating contract/SPARQL skill is source-independent; Documents, reviewed mappings and seeds supply configured knowledge; retained acquisitions and validated discoveries supply learned source knowledge. Imported priors remain attributed configured support, not Ariadne observations. The persistent profile is the operational source model, not a schema cache or separate learning engine; see [knowledge layers](ARCHITECTURE.md#1-purpose-and-non-goals) and [operational source model](ARCHITECTURE.md#7-operational-source-model-persistent-profile). Revalidation/revocation are normal eligibility operations. The additional knowledge kinds described there are future possibilities, not product placeholders.

## 2. Required runtime and data-model deltas

Use one request/run record with `mode = ask | explore`, a source/view binding, budget, status, and artifact references. Mode changes the initial objective and completion criterion, not the semantic IR, validator, compiler, or evidence authority. Explore is explicitly initiated and stops at its budget or stopping condition; an Ask run can invoke the same bounded probe logic for a specific missing requirement.

Add a single registered **Resource** concept for domain references, source documentation, and reviewed reusable querying skills. Its type/usage determines retrieval and authority: reference text may inform interpretation; a skill is an administrator-approved, versioned example or procedure constrained by the runtime's supported operations. Registering arbitrary prose does not make it executable policy or an authoritative graph observation. Removal makes a resource ineligible for new runs; historical provenance retains its version/hash and any excerpt needed to substantiate a persistent discovery, subject to source-access policy.

Stage 5 refines this: configured knowledge is deliberately supplied by humans, including multiple researchers, rather than only administrators. Resource kinds are documentation/reference/note/skill; review and activation are independent fields. Project participants can register ordinary contributions immediately. Shared visibility is enforced by the deployment access boundary, not display-name ownership. Trusted operators separately review semantic support, activate instruction-bearing skills and deactivate/supersede resources. [STAGE_5.md](STAGE_5.md) records the SQLite implementation and limits; no individual identity service is introduced.

Separate a validated, source-scoped **Discovery** from an Ask **QueryArtifact**. Ask artifacts are output files and minimal retrieval metadata with an expiry. A discovery may originate during Ask only after the existing validation and provenance rules pass. Before activation, its supporting evidence must be copied or retained independently in persistent knowledge; it cannot depend on an expiring Ask file. The semantic IR needs no new operator or provenance placeholder for this product shape.

## 3. Storage layout

This was the proposed layout. As implemented, resources, retrievals, receipts, observations and discoveries all live in `knowledge/knowledge.sqlite`, and notes are generated on demand. Each Ask run directory holds `question.txt`, `intent.json`, `query.rq`, `response.json`, `result.json`, `result.tsv`, `answer.txt`, `manifest.json` and its own `evidence.sqlite`. See [DEPLOYMENT.md](DEPLOYMENT.md#preflight-files-and-restart).

```text
configured-data-root/
  resources/                 registered, versioned source files and manifest
  knowledge/                 persistent evidence/profile store and derived notes
    knowledge.sqlite
    evidence/                retained payloads needed by active/historical discoveries
    notes/                   human-readable, source-linked recon reports
  query-artifacts/           ephemeral Ask output, separately deletable
    <run-id>/
      query.rq                exact dispatched SPARQL
      response.raw            exact endpoint response bytes, with media type in manifest
      result.json             validated lossless decoded bindings
      result.tsv              downloadable table when tabular
      answer.txt
      manifest.json           source/view, validation status, hashes, expiry
```

The query-artifact directory and retention are configurable; default retention is **24 hours from Ask completion**. Cleanup can run opportunistically on startup and requests, with no crawler or scheduler. Expired downloads return an explicit expired/not-found response. Apply source-view access controls to files and download routes. Resource files and validated recon evidence are never swept with Ask artifacts. Notes are readable derived views of persistent, cited observations, not a second truth store; edited commentary cannot silently activate discoveries. Recon runs may retain a bounded report and validated evidence without copying all exploratory noise into the profile.

## 4. Minimal UI/backend boundary

One thin application calls one runtime entry point for Ask and Explore. The backend owns configuration, access checks, model calls, budgets, evidence, endpoint admission, artifact writing, and download authorization; the UI sends objectives and renders returned state. Documents exposes register/list/remove resource operations. Explore exposes start/status/progress and cited notes/discoveries. Ask exposes submit/status, answer, exact query, results, and artifact downloads. A small HTTP API with polling or server-sent events is enough; no second orchestration service, queue, plugin framework, or general dashboard is required. Existing deployment identity and source-view enforcement remain explicit prerequisites for private data; the UI must not infer authority from a selected endpoint URL.

## 5. Runtime progress and token-rate reporting

Status: run-state progress is implemented; token-rate reporting is **not implemented** (deferred since Stage 3).

Publish a per-run state snapshot and small, ordered events: run ID, mode, state, time, and concise activity text. The UI vocabulary is `Idle`, `Interpreting`, `Retrieving context`, `Investigating`, `Querying endpoint`, `Validating`, and `Answering`, plus terminal `Complete`, `Needs input`, `Stopped`, or `Failed`. These are presentation states over the existing run lifecycle, not another lifecycle engine. Progress may report bounded probe counts and budget consumption; it must not imply exhaustive graph coverage.

While a model streams generation, show a rolling tokens/second rate computed from **adapter-reported output-token increments** over a recent monotonic-time window (initially about five seconds). The adapter may use provider usage events or an appropriate tokenizer; it must label estimates if counts are approximate. Show the rate only with enough measured events to compute it. If the provider cannot expose streaming/token increments, show `Generating · rate unavailable`; never fabricate a rate. Once generation ends, hide the rate and show the actual current state rather than `0 tokens/s`. An optional token-event callback on the provider adapter and one in-process progress publisher suffice; do not add a telemetry subsystem or require streaming from every provider.

## 6. Configuration changes

An administrator can register/select an endpoint profile without source edits: logical source ID, SPARQL URL (local, GlyCosmos, Wikidata, or another source), credential reference, authorized view, request timeout, rate/concurrency/query-cost limits, and any observed capability/revision information. Configuration selects the endpoint; model output cannot. Endpoint URL is not source identity: preserve source/view/revision, relevant configuration and inference-regime distinctions where available, using ordinary fields rather than an identity framework. A URL or advertised ontology alone does not qualify an endpoint or prove its populated paths. Private-source egress and retrieval partitions still apply.

Model configuration selects a provider adapter, model, local server or API base URL where applicable, credential reference, and context/output budget. Provider-specific streaming usage is optional. Resource registration records type/usage, origin, access partition, version/hash, and extraction details when needed for citable excerpts. Configure the query-artifact root and retention (`24h` default) independently from the persistent knowledge root. A small file-based configuration/manifest is sufficient; no dynamic provider or tool marketplace is implied.

## 7. Delete or simplify

- Treat Explore and Ask as two entries to one runtime, not separate engines.
- Generate recon notes from the evidence/profile store; do not maintain independent learned prose as authority.
- Use one registered-resource record and bounded retrieval path for references, source docs, and reviewed skills; distinguish usage through policy, not three subsystems.
- Derive progress from run state and provider token events; delete any proposed general telemetry layer.
- Replace the architecture's undifferentiated long-lived response-artifact store with separate persistent evidence and expiring Ask outputs. Persistent discoveries must be self-contained when Ask output is swept.
- Revise the former blanket deferral of a web UI: the small Documents/Explore/Ask interface is part of the product; a generic web platform remains deferred.
- Keep autonomous background crawling, full document management, vector search, model-authored executable skills, extra backends, and broader semantic operators deferred.

## 8. Staged implementation-plan updates

Stage 2 was completed as the synthetic, model-free compiler/executor/evidence proof. Its original exit criteria were verified independently of this product delta; see [STAGE_2.md](STAGE_2.md).

Stage 3 delivered the **Ask** fast path through a thin backend/UI slice, including exact SPARQL/results download, isolated query-artifact storage, 24-hour expiry metadata and run state. The later product requirement for rolling token-rate reporting was explicitly deferred by the Stage 3 instruction; see [STAGE_3.md](STAGE_3.md). An Ask request with unsupported meaning still returns `Needs input`; Stage 4 can investigate missing configured relation representations.

Stage 4 delivers explicit **Explore** and Ask-triggered bounded investigation through one resolver and the existing execution boundary. Validated discoveries and supporting receipts persist independently of Ask artifacts; cited notes are regenerated from retained records. Tests cover revocation, artifact deletion and no replay/background process. The implemented scope is configured one/two-edge candidate witnesses with curated semantic support, not arbitrary structure discovery; see [STAGE_4.md](STAGE_4.md).

Stage 5 adds collaborative **Documents**, bounded resource retrieval and three-action UI integration. It extends configured context and support dependencies through existing validation/eligibility boundaries. Endpoint/model profiles were delivered in the prior deployment gate. The refined Stage 5 scope and offline acceptance evidence are in [STAGE_5.md](STAGE_5.md); deterministic tests over a second structurally different RDF domain and one qualified real endpoint are now version-one requirements, while a second live domain and a second real provider are post-version-one milestones (see the [implementation plan](IMPLEMENTATION_PLAN.md)). Future evaluation must compare query construction before/after validated knowledge accumulation, including novel composition rather than only template replay. Optional TogoMCP/MIE priors and MCP integrations are not Stage 5 prerequisites. Stage 6 remains conditional on a demonstrated need for a second executor.
