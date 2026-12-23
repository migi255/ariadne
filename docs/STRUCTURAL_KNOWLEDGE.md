# Structural knowledge in the developer preview

## Observations and findings

The local RDF source and configured SPARQL transport execute admitted, bounded requests. A receipt retains the admitted plan, source and view, effective scope, result or failure, and integrity metadata. Named-graph plans constrain witnesses to the authorized view. Unknown graph occurrence remains an unresolved requirement.

A finding records a claim derived from validated receipts. It distinguishes an existence witness, a sample with stated limits, and an exhaustive observation within a stated scope. Bounded bridge discovery records tested anchors, alternatives, and search completeness. A supported path records structure. An interpretation records configured or operator-attributed meaning and links to its evidence separately.

## Retention and eligibility

SQLite retains receipts, findings, interpretations, and dependencies. On reuse, eligibility checks the supporting evidence, view and scope, freshness, revocation, and contradictions. Structural eligibility and suitability for answering are separate. Consumers must evaluate candidate routes for their question and abstain when applicable alternatives disagree. The [limitations](LIMITATIONS.md) explain the current anchor and scope boundaries.

Local content fingerprints apply to the content they cover. Remote count or sample indicators can detect some changes and expire. Unchanged indicators carry weaker evidence. A source change can withhold a finding without erasing its historical support.

## Export and consumers

The versioned [knowledge package](KNOWLEDGE_PACKAGE.md) exposes findings, graph witnesses, evidence strength, freshness, and withholding reasons. Downstream consumers can inspect the claim and evidence before deciding how to use it. [SPARQL lint](SPARQL_LINT.md) and query-time advice provide scoped feedback. They do not confer execution authority.

Ask accepts typed proposals from its model provider. The runtime controls grounding, compilation, admission, execution, validation, and persistence. Operators control policy and trusted interpretation. Model output does not widen source scope or confer authority. The [historical design](ARCHITECTURE.md) includes proposals alongside earlier implementation milestones.
