# Deployment/configuration gate

Deployment support is complete; scientific GlyCosmos exploration and the remaining Stage 5 work have not begun. [Deployment instructions](DEPLOYMENT.md) are the startup reference.

## Size and dependencies

Production Python grew from **1,544 to 1,942 physical lines: +398**. This uses the same measurement as previous gates: `wc -l src/ariadne/*.py`, including blank lines, comments and docstrings, excluding tests, configuration, resources and documentation.

| Module | Before | After | Added |
| --- | ---: | ---: | ---: |
| `deployment.py` | 0 | 230 | 230 |
| `http_source.py` | 0 | 105 | 105 |
| `__main__.py` | 28 | 47 | 19 |
| `ask.py` | 456 | 458 | 2 |
| `evidence.py` | 219 | 222 | 3 |
| `provider.py` | 76 | 88 | 12 |
| `sparql.py` | 319 | 327 | 8 |
| `web.py` | 189 | 208 | 19 |
| Unchanged `__init__.py`, `ir.py` | 257 | 257 | 0 |
| **Total** | **1,544** | **1,942** | **398** |

No dependencies were added. TOML, HTTP, configuration checks and diagnostics use Python's standard library; Pydantic and RDFLib were already present. Python 3.11+ remains required.

The two new production modules contain deployment assembly/configuration and HTTP result acquisition. There is no new planner, executor protocol, discovery framework, telemetry service or configuration inheritance.

## Public surface

- `deployment.Config`, `ModelSettings`, `SourceSettings`, `ConfigError`: strict, immutable settings, containing secret references rather than secret values.
- `deployment.load_config(profile)`, `make_runtime(config)`, `preflight(profile)`, `serve(profile)`.
- `http_source.HttpSource`, `SparqlError`, `validate_url(url)`.
- Existing `ModelError` now distinguishes protocol failures from unreachable endpoints; the existing OpenAI-compatible provider accepts a configured token cap and protected secrets.
- `AskRuntime` accepts an absent curated profile as empty knowledge. This does not make previously unsupported questions supported.
- CLI entry point: `ariadne serve --profile NAME` and `ariadne check --profile NAME`; existing evidence inspection/export commands remain available.

## Configuration and deployment

One TOML profile plus explicit `ARIADNE_*` environment overrides selects model URL/name, SPARQL URL, logical source/view, optional revision/inference/default graph and reviewed mappings, timeout/response limits, UI bind, storage and retention. Secret values come only from environment references. Switching services requires no Python edits and performs no fallback or source-mapping rewrite.

Persistent evidence remains `var/knowledge/knowledge.sqlite`. Ask runs remain `var/query-artifacts/<run-id>/`, with 24-hour retention metadata by default and no scheduled deletion. Both directories are required to be separate. Configuration and mappings must be outside those writable trees.

Host-specific URLs and the served model name are in ignored `profiles/host.local.toml`; Compose network selection and secrets belong in ignored `.env.local`. Local profiles/env files are excluded from the image build context. No existing model/SPARQL service was changed or queried.

Optional Docker deployment joins a manually selected existing external network, or two existing networks using the small Compose override. Only Ariadne joins them. The model and SPARQL services are neither published nor rebound. Ariadne is non-root, has a read-only root/config mount, dropped capabilities, `no-new-privileges`, CPU/RAM/PID limits, two explicit writable mounts and loopback host UI publication. No outbound isolation is claimed.

## Verification

**30 new tests; 164 total passed** using:

```sh
PYTHONPATH=ariadne/src .build-venv/bin/python -m unittest discover -s ariadne/tests -q
```

Tests cover strict/named profiles, environment overrides, endpoint/model switching, secret references and non-disclosure in successful artifacts/exports and errors, configuration/resource separation, source/profile mismatch, model/SPARQL reachability versus protocol failures, independent checks after endpoint failure, filesystem/SQLite permissions, missing/disabled packaged skills, redirects, compiled-request/source tampering, model output authority, configured UI binding and Host/Origin rejection.

HTTP is mocked. The successful Ask test's SPARQL receiver actually executes the compiled query with RDFLib over the existing synthetic fixture and compares the result with independently authored expectations and the test-only semantic oracle. Its normal path remains **one model call, zero recon probes, one final SPARQL call**. It retains exact SPARQL and faithful raw results through the existing receipt/artifact path. The preflight success case independently uses one model call and one compiled constant-false ASK, with a memory-only diagnostic receipt and no learned discovery.

Both shared-network and split-network Compose files passed `docker compose config` validation with placeholder external network names. No Docker network/service changes were made. Image build, container startup and live HTTP listeners were not verified: Docker daemon access is unavailable in this workspace. Tests validate CLI assembly and mocked HTTP contracts, rather than claiming a deployed container.

**Actual GPT-OSS and GlyCosmos connectivity is not verified from this workspace and was not attempted**, as requested. Run the real preflight on the target host after selecting its existing networks and supplying its local configuration.

Subsequent **operator-reported target-host verification** passed: Ariadne joined the two existing internal model/SPARQL networks using the split-network override. Host port publication initially remained unrealized (`NetworkSettings.Ports` reported `{"8765/tcp": null}`) although the requested binding was present and Ariadne was healthy. Joining an additional non-internal UI bridge restored loopback host access. The UI GET and full preflight then passed (`ok: true`), including model, SPARQL, storage and skill checks. Preflight also passed after the old Data Recon runtime and relay were stopped, confirming direct service connectivity without those components. The optional UI-network override supports this topology without changing either backend network. These are deployment/connectivity findings, not scientific GlyCosmos qualification or general endpoint semantic validation.

## Preserved authority and simplifications

The HTTP source changes only acquisition beneath the existing deterministic compiler, issued-request tamper checks, single-use admission, result validation and evidence retention. Standard SPARQL JSON `head.link` metadata is accepted as non-authoritative metadata; no new semantic operator is admitted.

An HTTP receipt records a connection/configuration descriptor, not a captured remote graph. Its existing `source_sha256` field hashes that descriptor; it must not be read as a remote dataset fingerprint. Optional revision/inference information is administrator-asserted. The retained transport version is not an endpoint engine-conformance claim. HTTP descriptors cannot substitute for the local snapshots required by the current discovery validator. Remote reconnaissance/discovery activation remains disabled until source freshness and endpoint cost protection are qualified; connectivity alone cannot establish those properties.

Configuration supplies endpoints and scope. The model still supplies only locally validated intent; it cannot register endpoints, alter scope/configuration, choose files or raw queries, or activate discoveries. An absent mapping profile is empty knowledge, not an implicit synthetic or dataset-specific default.

The smaller implementation reuses the existing runtime and web surface, adds no generalized backend/configuration framework, and keeps later resource ingestion, cleanup scheduling and scientific remote qualification deferred.
