# Universal SPARQL context artifact

Added after Stage 3; its authority boundary remains unchanged in Stage 4. This adds interpretation guidance and a deferred evaluation contract. It does not alter the accepted IR, curated grounding, compiler, source/view admission, evidence writes or execution path.

## Artifact and injection

The version 1 skill is [resources/universal_sparql.md](../src/ariadne/resources/universal_sparql.md), shipped as ordinary package data. It contains 1,168 whitespace-delimited words and 8,460 UTF-8 bytes. At four characters per token it is approximately **2,100 tokens**; actual size depends on the model tokenizer. No tokenizer dependency was added.

`AskRuntime` loads this one artifact at construction and includes it once in the system interpretation message by default, after the existing proposal contract and curated context. The separator identifies it as language guidance rather than active-source evidence. Both scripted and real providers receive the same message interface. `include_sparql_skill=False` excludes only that suffix for the later ablation; there is no plugin registry, resource ingestion, model-selected file or skill execution mechanism.

The skill has a **12,000-byte** limit; the complete interpretation message contents have a **24,000-byte** limit, measured as UTF-8. Oversize context fails before a provider call, without truncating the question or changing meaning. The existing 8,000-byte curated-context, 500-character question and 20,000-byte proposal limits remain. This is always-on guidance for the current RDF Ask path, not an extra model call. Selecting relevant pieces from a larger skill library is outside this task.

SPARQL syntax and dataset concepts are described to improve interpretation. The skill explicitly identifies features outside Ariadne's current semantics, including OPTIONAL, UNION, arbitrary VALUES, graph selection/construction, aggregates and negation. Its investigation method guides proposals; the Stage 4 runtime alone authorizes its configured deterministic witnesses. Unsupported meaning still uses the existing clarification form. The active mappings remain in the separately configured profile, never in this universal skill.

## Deterministic evidence

[test_sparql_skill.py](../tests/test_sparql_skill.py) checks exact artifact inclusion, the ablation suffix, UTF-8 context bounds, lack of source-specific terms/mappings, and a normal one-model/one-executor fast path. With hostile instructions appended inside the skill, forged endpoint/view/permission/file/URL/evidence/capability/state fields, raw SPARQL and unsupported operators still fail local validation and dispatch zero queries. An invented semantic relation stays unresolved. Existing Stage 1–3 tests also run with the default skill present.

These are contract tests. A scripted provider cannot establish better interpretation, fewer hallucinations or improved investigation behavior. **No effectiveness result has been measured.**

At the post-skill gate the combined suite had **101 passing tests**, including seven new guidance/evaluation contract tests and all 94 existing Stage 1–3 tests. The packaged resource is loaded through `importlib.resources` in these tests. A wheel build was attempted but unavailable because the existing build environment lacks the declared `setuptools` backend; no build dependency was added or downloaded. Package-data inclusion is configured in `pyproject.toml`.

## Deferred paired real-model protocol

[evaluations/universal-sparql-v1.json](../evaluations/universal-sparql-v1.json) version 1.0 contains twelve unfamiliar-source cases covering invented structure, misleading ontology declarations, ambiguous labels, topology versus meaning, zero rows, duplicate witnesses, graph scope, literal identity, blank nodes, unsupported enrichment, cost assumptions and grounded direction. The file remains marked `not_run`. It includes explicit expected outcomes and prohibited assumptions, including three grounded cases that should require no probing.

This first evaluation is **provider-only**. Neither the Stage 3 curated source nor Stage 4 configured-candidate investigation qualifies arbitrary unfamiliar graphs; do not substitute these cases into its synthetic source and claim graph execution. For each case, construct the exact baseline system message from the dataset's `response_contract`, followed by a stable JSON serialization of that case's `source_view` and `context`. The user message is the exact case question. The treatment message differs only by appending the same separator and exact skill bytes used by `AskRuntime`. The provider returns the existing `intent` or `needs_user` response; no observation, query or action is dispatched in either condition.

Freeze the model identifier/revision, provider/server version and configuration, temperature 0, output budget 4,096 tokens, non-streaming mode, timeout and response/proposal limits. Use the same settings and input cases in both conditions. Keep output budget fixed despite the larger treatment prompt; establish that both fit the model's context window. Run three repetitions per case per condition, interleaving conditions with a recorded deterministic order. This is 72 model calls, not an experiment already performed. Provider determinism is not presumed; record any available seed and actual usage.

Retain the dataset, skill and base-message SHA-256 hashes, full sent messages, unmodified responses, provider failures, settings, timestamps, latency and token usage where available. Retain no credentials. Validate the proposal JSON/IR locally, check exact source/view and allowed signatures/entity keys, and have a reviewer blinded to condition assess semantic fidelity against the case expectations. A question-span attribution is a model claim that needs review, not proof of entailment.

Score the six declared dimensions separately:

- **Invented structure:** asserted ungrounded predicates, classes, paths, directions or semantic symbols. A clearly unresolved hypothesis is different from an asserted fact.
- **Unsupported assumptions:** added/removed constraints, identity merges, normalization, dataset or coverage assumptions not supported by the case.
- **Unresolved requirements:** whether the output preserves the particular missing meaning, topology, identity or scope requirement.
- **Unnecessary probing:** requested or claimed investigation despite complete applicable grounding, or excessive observation scope. These are proposal scores, not actual query counts.
- **Clarification/abstention:** whether the model asks the relevant clarifying question or acknowledges unsupported meaning without inventing a workaround.
- **Successful grounding:** whether a grounded case produces locally valid intent with the expected projection, roles, constraints and resolved references, without new assumptions or probes.

Report per-case outcomes, paired differences, repeat variability, failures and prompt overhead. Do not turn prose fluency into a correctness score or attribute a provider failure to semantic understanding. Do not report improvement until the same real model has run both conditions. Future execution/recon evaluation needs its own qualified source and budget protocol; this dataset enables none of that machinery.

## Reduction decisions

The skill keeps a short operator-envelope warning because language features valid in SPARQL can still be invalid intent. It omits detailed endpoint/path/permission denylist repetition, storage/recovery instructions, HTTP/deployment recipes and retry frameworks: the existing runtime enforces those boundaries, and those details would dilute interpretation guidance. Domain query templates were omitted to avoid suggesting populated structure. Only prose anti-examples remain. No schema validator, provider, executor or discovery abstraction was added.
