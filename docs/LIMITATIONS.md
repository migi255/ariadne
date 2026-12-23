# Developer preview limitations

- **New anchors.** A retained bridge provides a candidate structural route. A previous search can be reused without probing a newly requested anchor. Check current applicability before relying on the route and retain unresolved outcomes when evidence is missing.
- **Coverage.** A witnessed relationship establishes occurrence in the tested view. Completeness requires evidence about the relevant population and a complete evaluation. Evidence from an earlier graph scope does not establish completeness over an expanded scope. An old finding may stay eligible within its original scope while coverage of a new graph is unknown.
- **Remote freshness.** Counts and sample digests can detect some changes. Matching indicators cannot establish that an endpoint is unchanged. Interpret freshness in light of evidence age, source qualification, and any rechecks.
- **Scientific meaning.** Graph topology, identifiers, labels, and query results require separate evidence and appropriate authority before they support a scientific interpretation.
- **Exploration.** Ask and the UI rely on a curated profile and bounded candidate exploration. Autonomous remote Explore remains gated. Direct, operator-configured SPARQL APIs have their own scope and admission rules.
- **Deployment.** The UI has no built-in user authentication. Use loopback or an appropriately access-controlled deployment.
- **Evaluation.** [M1c](M1C_EVALUATION.md) demonstrates the mechanism on synthetic fixtures. The [drift experiment](../evaluations/maintenance/FEASIBILITY-DRIFT.md) reproduces issues with applicability and scope growth. Exploratory live studies leave general effectiveness open.
