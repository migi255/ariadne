# Independent evaluation guide

This snapshot is derived from original revision `c138b2bd2f24635f00df081bc14ed400236388c2`. All files under `src/ariadne/` and the MIE adapter are byte-identical to that revision. The earlier publication candidate supplied the license, package metadata and disclosure-reviewed documentation. This candidate restores additional implemented components, tests, deployment templates and architectural documents. The original development history, untracked research drafts and historical live-resource evidence remain with the maintainer. This repository has a fresh snapshot history.

Ariadne is an optional offline development and investigation tool. External projects can consume its versioned knowledge package and use their own deterministic browsing and maintenance workflows. No production dependency or integration is required.

## Evaluate the implementation

Install in an isolated Python 3.13 environment using the README. Python 3.11 is the declared minimum; the verified reference is 3.13. For the complete repository test suite, install PyYAML for optional evaluation tooling and use an environment that permits local sockets. Linux namespace tests additionally require user and network namespaces, `unshare`, `ip` and mount operations. Node is optional for UI script checks.

```sh
.venv/bin/python -m pip install PyYAML
.venv/bin/python -m unittest discover -s tests -v
node tests/researcher_ui_checks.js src/ariadne/resources/researcher.html
```

The deterministic tests use synthetic RDF and mocked HTTP. Several experimental gateway tests start local mock servers or test Linux isolation. Historical GlyGen and GlyCosmos advice regression cases skip if their original evidence packages are unavailable. The rest of the advice suite runs on synthetic data. Live source and model qualification is outside the offline suite.

| Area | Implemented interface | Tests |
|---|---|---|
| Scope and execution | `ir.GraphScope`, `sparql.LocalDatasetSource`, `http_source.HttpSource`, `GroundedPlan` | `test_graph_scope.py`, `test_remote_findings.py`, `test_stage2.py` |
| Structure discovery | `exploration.observe_graph_occurrence`, `inspect_neighborhood`, `profile_graph`, `discover_bridge` | `test_graph_scope.py`, `test_neighborhood.py`, `test_profiles.py`, `test_inventory.py`, `test_bridges.py`, `test_value_maps.py` |
| Coverage and ambiguity | `exploration.compare_paths`, `EvidenceStore.answer_routes` | `test_coverage.py`, `test_ambiguity.py` |
| Persistence and meaning | `EvidenceStore`, `Finding`, `Interpretation`, `finding_status`, `revoke` | `test_findings.py`, `test_interpretations.py` |
| Audit | `claims.read_claims`, `verify`, `audit` | `test_claims.py` |
| Export and use | `package.knowledge_package`, `lint.lint`, `advice.advise`, `adapters/mie/ariadne_mie.py` | `test_package.py`, `test_lint.py`, `test_advice.py`, `test_mie_adapter.py` |
| Ask and UI | `ask.AskRuntime`, `provider`, `web`, `documents` | `test_stage3.py`, `test_stage4.py`, `test_stage5.py`, `test_ask_reliability.py`, `test_researcher_ui.py` |

The `evaluations/togomcp/` and `evaluations/glygen/` helpers included here support existing offline regression tests and historical experiments. They are experimental consumer-side tooling; the Core works without these helpers and without MCP. Third-party servers, external configuration, sessions, source result packages and live study artifacts are excluded.

## Suggested independent research exercise

Use the synthetic graph fixtures or an explicitly authorized local RDF snapshot. Supply a `SourceView` and `GraphScope`, create an `EvidenceStore`, profile selected graphs and use supplied identifier schemes and anchors to discover bridges. Consult the tests for complete examples of constructing these objects and calling APIs. Export a knowledge package and examine its evidence class, witness graphs, dependencies, freshness, and withholding reasons. Compare the result against a conventional RDFLib/SPARQL investigation and repeat with another anchor and a changed source.

A shared disease association can motivate a candidate relationship between a glycogene and a glycoprotein. Independent gene-product evidence or other attributable evidence must support a gene-to-protein conclusion. A route through a disease hub is only a structural observation. The operator decides scientific meaning. The Core can explore, retain and recheck structural evidence, while release-specific biological qualification and deterministic browsing are external responsibilities.

## Evidence and limits

- [M1c](M1C_EVALUATION.md): deterministic fixture evidence of persistent learning, compared with static, no-memory and naive-cache approaches. The historical ambiguity-safety run reports 45/45 correct answers for persistent and no-memory, with 540 versus 810 discovery probes and zero versus zero stale errors. Naive reuse scored 30/45 with 15 stale errors.
- [Structural drift feasibility](../evaluations/maintenance/FEASIBILITY-DRIFT.md): retained evidence of source-change withholding, incomplete new-anchor validation and unknown coverage after graph scope expands.
- [Limitations](LIMITATIONS.md): bridge discovery requires anchors and identifier schemes, bounded depth and search limits; the same prior search can be reused for untested anchors. Scope growth needs an explicit renewed investigation. Remote indicators and TTLs provide limited change detection. General autonomous exploration, scientific interpretation, automatic release reconciliation and scheduled maintenance remain incomplete or proposed.
- Historical live studies of GlyCosmos and GlyGen were exploratory and reported mixed query-cost and correctness outcomes. The raw evidence and study narratives are withheld pending redistribution review. These studies do not establish general effectiveness.

The [charter](PROJECT_CHARTER.md) describes project intent and invariants. The [architecture](ARCHITECTURE.md) and [implementation plan](IMPLEMENTATION_PLAN.md) record proposed designs and historical milestones. Use the source and tests to establish current behavior. Some historical documents refer to local artifacts and earlier plans omitted from this snapshot; the original is retained locally.
