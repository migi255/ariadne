# Stage 1 synthetic questions and counterexamples

These fixtures are small relational graphs, not GlyCosmos data or RDF ontology entailment tests. Expected results below were authored explicitly and reviewed against the fixture during implementation. No model produced the expected answers and no claim of independent domain-expert review is made.

The logical readings are specified here; Stage 1 does not interpret the English automatically. Helper origins identify relevant source text but do not prove natural-language entailment.

| Question / chosen reading | Expected result in `graph.json` | Discriminating trap |
| --- | --- | --- |
| Which entities belong to the glycan population? | `direct`, `contextual`, `shared`, `untyped`, `misleading` | `untyped` has no explicit class assertion. Unary population membership is independently supplied. |
| Which glycans have a **direct** human organism annotation? | `direct`, `untyped` | `contextual` is directly annotated mouse; `misleading` points to a different entity with label “human.” |
| Which glycans have a **record-context** human association? | `contextual`, `shared` | Two records witness `contextual`; it appears once in a distinct entity projection. |
| Which entities have label “human”? | `human`, `impostor` | Matching labels do not establish identity. A later resolver must disambiguate. |
| Which glycans have mass greater than 130 in the fixture's integer scale? | `shared` | `contextual` equals 130, so changing `gt` to `ge` changes the result. All six comparison operators have explicit expected boundary results in tests. |
| Which entities have reviewed=true? | `direct` | Boolean true cannot be coerced to integer 1. |
| Does any entity have a direct human annotation? | `true` in this finite interpretation | No conclusion about live-graph completeness follows. |
| Does any entity have an annotation to the absent test constant? | `false` in this finite interpretation | This does not resolve the identity of an unknown entity or prove real-world absence. |
| Which glycans also have the literal label “human”? | Empty | Both predicates must hold for the **same** bound entity; unrelated matching rows cannot satisfy conjunction. |
| Which glycan/record pairs witness a contextual human association? | (`contextual`, `r1`), (`contextual`, `r2`), (`shared`, `r3`) | Projecting the record preserves three distinct tuples; projecting only the glycan yields two. |

The intentionally false ontology note says every glycan has an explicit class and exactly one direct organism relation. The evaluator does not consult it. The population and actual relation tuples contradict it.

`counterexample.json` changes the populated relations while keeping the identifiers `direct` and `contextual`:

- The direct-human query returns `contextual`.
- The contextual-human query returns `direct`.

Tests also remove correlated witnesses, add duplicates, reverse argument order, exchange relation roles, reorder conjunctions, rename variables and change the fixture view/signature. These cases test meaning and boundaries rather than exact query text. There is no SPARQL compiler in this stage.
