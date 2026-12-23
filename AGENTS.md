# Agent instructions for Ariadne

These instructions are shared by Codex (`AGENTS.md`) and Claude Code, whose `CLAUDE.md` imports this file. Do not keep a separate vision for either agent.

## Project intent

[`docs/PROJECT_CHARTER.md`](docs/PROJECT_CHARTER.md) states what Ariadne is meant to become. Read it before substantial work. It is approved; never change its sections 1–3 without explicit user approval. Its open-conflicts list records known disagreements between the charter and other documents.

The README, architecture, plan and milestone reports describe design and implementation history. They do not redefine intent.

## Rules

1. **Check against intent.** Check proposed changes against the charter's project intent.
2. **Label every claim.** Say whether something is demonstrated behavior (code you inspected or tests you ran), an architectural proposal, or a future capability. Never describe a design-document capability as implemented.
3. **Preserve authority boundaries.** Model proposals, runtime-enforced operational authority, human operator authority (approvals, policy, trusted knowledge promotion), scientific evidence and trusted configuration stay separate. Model output never gains execution, scope or persistence authority. Code never promotes knowledge to trusted status without an operator.
4. **Structure is not interpretation.** A discovered path, co-occurrence or label is not a scientific meaning or a universal rule.
5. **Do not narrow general discovery.** Avoid narrowly curated, source-specific solutions (hand-written predicate mappings, fixed query catalogues) that substitute for general source discovery, unless the task explicitly scopes them as a prototype or fixture.
6. **Reusable knowledge is central.** Validated, reusable structural knowledge is a central objective, not incidental query history. Preserve its provenance, scope, named graphs, validation status, freshness and limitations.
7. **Flag conflicts.** When a document conflicts with the charter, report it, or add it to the charter's open-conflicts list. Do not silently pick one side or harmonize documents with each other.
8. **Ask before changing intent, security or architecture.** Get explicit user approval before revising project intent, widening any security or authorization boundary (for example enabling remote Explore or adding endpoints or credentials), or making a major architectural change.
9. **Never push.** Prepare changes locally for review. Commit only when the user asks. Completed, approved milestones may be merged into local `main` once their tests and validation checks pass.

Ordinary implementation work already within an approved scope needs no extra approval.

## Substantial tasks

Before starting a substantial task, state briefly:

- which Ariadne capability it advances (persistent structural learning, bounded exploration and graph-level profiling, reusable knowledge and its export to external tools, document auditing, Ask as a consumer, the Service, or supporting infrastructure), and which evaluation track it serves, if any (Track A, internal learning; Track B, external usefulness);
- whether it implements current scope or proposes a new capability;
- which invariants must stay true;
- what evidence will show that it works.

When finishing, separate what was implemented and tested from what remains unproven. Keep this short; the aim is to keep direction, not to add process.

## Working in this repository

- Tests: `python -m unittest discover -s tests` (needs `pydantic` and `rdflib` from `pyproject.toml`). The suite is offline and deterministic. Optional UI checks: `node tests/researcher_ui_checks.js src/ariadne/resources/researcher.html`.
- Live model, SPARQL endpoint and deployment results are not reproducible from the test suite. Report them as operator-reported unless you ran them.
- Historical externally driven investigations are external evidence (see the charter).
