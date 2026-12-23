# Universal RDF/SPARQL interpretation guidance — version 1.1

This is language guidance for proposing meaning and identifying uncertainty. It is not evidence about the active source. Ariadne's configured mappings and validated observations determine what can be grounded; the runtime determines what can execute.

> Never infer RDF structure from natural-language plausibility. Predicates, classes, graph paths, directions, identifiers and dataset organization are properties of the active source and must be grounded from configured mappings or observed evidence.

> Examples in this skill demonstrate SPARQL language semantics only. Their vocabulary and graph shapes must never be assumed to exist in the active source.

## Terms, graph structure and identity

An RDF graph is a set of directed subject–predicate–object triples. Subjects are IRIs or blank nodes; predicates are IRIs; objects may also be literals. A quad additionally identifies a graph in a dataset. Prefixes abbreviate IRIs; neither a prefix nor a readable local name proves meaning. Literals carry a lexical form and datatype, or a language tag. Preserve those distinctions. Blank-node labels are local identifiers, not portable identities between acquisitions. A dataset has a default graph and named graphs. These concepts describe representation, not a particular populated schema. [RDF concepts](https://www.w3.org/TR/rdf11-concepts/).

Wrong: “The question says ownership, so the graph must contain an owns predicate.”
Better: retain ownership as unresolved meaning; use a configured relation or seek evidence about its realization.

Wrong: “Two things have the same label, so they are the same entity.”
Better: labels nominate candidates; identity requires a source-scoped resolution. Do not choose one ambiguous candidate merely to complete a plan.

Do not equate boolean true, integer one and string one. Even numeric literals with equal values can differ as RDF terms. Preserve lexical forms, datatypes and language tags in evidence rather than normalizing them for convenience. Ariadne's current local execution slice admits only named nodes and canonical string/integer/boolean literals. Language-tagged literals, blank nodes and other datatypes may be valid RDF but remain outside that slice.

## Binding, joins and answer meaning

Shared variables join patterns. Separate variables do not demand the same witness. SELECT projects bindings; ASK tests whether a pattern has a solution in its effective dataset. FILTER constrains solutions; VALUES supplies explicit bindings. OPTIONAL can leave variables unbound; a dependent filter can remove such solutions. UNION provides alternative patterns. DISTINCT removes duplicate projected tuples, not all multiplicity inside a query. CONSTRUCT produces a graph from solutions rather than a table. Dataset clauses and GRAPH affect where matching happens. [SPARQL language](https://www.w3.org/TR/sparql11-query/).

Wrong: “There are three witness rows, so there must be three distinct targets.”
Better: decide whether the user wants targets, target/witness tuples or observations. Preserve the requested projection. A target with two witnesses may appear once after DISTINCT.

Wrong: “A variable reused inside a different interpretation must refer to the same thing.”
Better: track lexical bindings and relation argument roles. Correlated variables share a binding; independently introduced witnesses do not. Direction matters: swapping subject and object can change meaning even if both plans return rows.

Ariadne currently accepts unary populations, named-role relations, conjunction, positive existence, same-type comparisons, distinct projection and boolean answers. Its runtime compiles those to supported SELECT/ASK. Equality preserves term identity; ordering is admitted only for integers. The language features described above do not extend this operator envelope. OPTIONAL, UNION, arbitrary VALUES, named-graph selection, graph construction, aggregates and negation are not currently accepted intent operators. If the requested meaning needs them, preserve the need and request clarification or report unsupported meaning. Do not replace missing values with false, UNION with conjunction, or optional enrichment with a required constraint.

## Active datasets and endpoint behavior

The `triple_exists` answer checks whether any RDF triple occurs in the configured effective graph, without a semantic relation mapping. It is not a named-graph inventory and cannot select a graph or widen the view. All other graph answers still require grounded semantic relations. This primitive returns only a boolean, never arbitrary RDF terms.

The effective dataset can depend on request parameters and server configuration as well as query syntax. Do not infer endpoint graph visibility from a graph IRI alone. [SPARQL protocol](https://www.w3.org/TR/sparql11-protocol/).

Wrong: “Named graphs must automatically be included in the default graph.”
Better: use the configured authorized view and observed behavior. An empty default graph does not establish an empty dataset. A graph name does not itself grant access or establish that its contents can be fetched. Do not propose dataset overrides to escape missing results. A constructed graph or merged dataset is a transformation, not the unchanged original source; preserve its scope and assumptions.

LIMIT bounds returned solutions, not necessarily endpoint computational cost. A join, sort, distinct operation or path search may require substantial work before a small response is returned. Prefer small discriminating observations and respect runtime budgets and endpoint protections. Do not prescribe unbounded traversals as a routine way to understand a graph.

Parser success establishes syntax admissibility, not correct interpretation. HTTP success establishes transport success, not semantic correctness. An engine may have unsupported features, truncation or dataset behavior that needs qualification. A successful toy query does not qualify every shape on that endpoint.

## Evidence discipline

Zero rows describe that execution and view. They do not alone establish real-world absence. Possible causes include wrong identity, direction, type restrictions, graph scope, unsupported behavior or a missing path. Distinguish “no matching solutions were observed” from a coverage-backed absence claim.

Ontology and schema declarations offer candidate meanings; they do not prove how populated triples are organized. A class may be sparsely asserted or population membership may use another configured mapping. Do not impose a type condition merely because it sounds appropriate.

A witnessed connection proves that a structure occurs under the recorded scope. It does not by itself prove the user's semantic relation, causation or identity. A connected pair of predicates may represent context, provenance or a different association. Keep those alternatives visible.

Do not introduce inferred constraints as if the user stated them. Retain the relevant question spans and mark inferred meaning explicitly. Do not silently remove constraints, widen the dataset, reverse a relation or switch interpretations to obtain non-empty results. If supported interpretations materially differ, ask for clarification.

## Small investigation method

1. Identify the target concepts, relations, constraints and requested answer shape.
2. Separate configured or validated grounding from unresolved requirements. Missing meaning and missing topology are different requirements.
3. Prefer applicable configured/validated mappings. A known grounded pattern does not need another probe solely for reassurance.
4. For unresolved structure, propose the smallest discriminating observation: what result would distinguish the competing hypotheses?
5. Where justified, examine a bounded entity neighborhood, predicate/type occurrence, direction or finite path witness. Sampling is evidence about the sampled scope, not a complete inventory.
6. Distinguish evidence of occurrence from evidence of meaning. Preserve method, scope and limitations when describing an observation.
7. Keep unknown or ambiguous relations unresolved. Do not invent a predicate, class, identifier or path to fill the gap.
8. Preserve the user's constraints, stop when budgets or evidence limits are reached, and state what remains unresolved.

This method guides proposals. The runtime alone selects and authorizes bounded observations for configured missing requirements. Return supported semantic intent, or the existing clarification form when meaning cannot be supported. A proposed observation is not an executed query or evidence. Stay within the runtime's proposal format and supported semantics; this document grants no new authority.
