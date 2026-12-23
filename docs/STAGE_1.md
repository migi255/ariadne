# Stage 1: semantic contract and results

**Complete. Stage 2 has not begun.** This document records the implemented subset of [the architecture](ARCHITECTURE.md), rather than treating the proposed architecture as an implementation checklist.

## Scope and size

Production consists of [ir.py](../src/ariadne/ir.py) and the existing package version file. There is no compiler, executor, model adapter, planner, grounding resolver, database, capability registry or investigation lifecycle, including placeholder interfaces for those components.

| Measure | Actual |
| --- | ---: |
| `ir.py`, physical lines including comments/docstrings/blanks | 254 |
| Existing `__init__.py`, physical lines | 3 |
| **Total production LOC, physical lines** | **257** |
| Nonblank, non-comment lines, including docstrings | 183 |
| Public record types | 17 |
| Public functions | 2 |
| Provider/executor protocols or abstract interfaces | 0 |

The implementation adds one direct runtime dependency: **`pydantic>=2.11,<3`**, tested with **2.11.4**. It supplies strict recursive JSON decoding, immutable records, unknown-field rejection and JSON Schema generation. Its normal transitive dependencies are required by Pydantic; no HTTP, RDF, model-provider, storage or orchestration library was introduced. `setuptools>=68` was already the packaging build dependency. Tests use standard-library `unittest`; there are no new test dependencies.

## Public surface

Import from `ariadne.ir`; the package root still exposes only version metadata.

| Types/functions | Meaning |
| --- | --- |
| `SourceView`, `EvidenceRef` | Opaque source/view identity and a scoped evidence key. Neither proves access, existence or sufficiency of evidence. |
| `Origin` | `stated` or `inferred`, with a half-open character span in the original question. |
| `Parameter`, `Signature`, `Argument` | Typed variable/role declaration, fixed-arity relation signature and named argument. |
| `Variable`, `Literal`, `Entity` | Bound variable reference, strict scalar, and source-scoped candidate entity key. |
| `Relation`, `All`, `Exists`, `Compare` | The four admitted formula nodes. |
| `Project`, `Boolean` | Distinct tuple projection or a boolean formula result. |
| `Intent` | Version `0.1`, original question, source/view, proposed signatures and one answer expression. |
| `Requirement` | An unresolved obligation: kind and owner path. No status, resolver or activation mechanism. |
| `parse_intent(text)` | Decode JSON, reject unsupported structure/version, validate semantics, return an immutable `Intent`. |
| `validate_intent(intent)` | Check the complete structural contract and return unresolved requirements. |

All records reject unknown fields. Fields are strict and nested sequences are tuples. Direct construction checks field types, but cross-node checks belong to `validate_intent`; callers constructing records directly must call it. Untrusted serialized input should enter through `parse_intent`, not through low-level Pydantic construction/copy methods that intentionally permit bypassing validation.

Pydantic validation errors and semantic-contract errors are `ValueError` instances. No custom error hierarchy is necessary yet. JSON Schema is available through `Intent.model_json_schema()`; no generated schema copy is checked into the repository.

## Exact admitted semantics

The reference interpretation is a finite, typed set of relation tuples for one explicit source/view. It does not inspect RDF, schema descriptions, model output or ontology axioms.

| Construct | Meaning and restrictions |
| --- | --- |
| Population membership | A unary `Relation`, such as `glycan(member=g)`. It is not automatically an RDF class assertion. |
| Fixed-arity relation | Membership of a tuple under the declared named roles. Role names and types must match exactly; argument serialization order is irrelevant. |
| `All` | Nonempty logical conjunction. All children share their enclosing bindings; reordering does not change meaning. |
| `Exists` | There is at least one assignment to locally declared variables satisfying its body. It can correlate with outer variables. Local bindings cannot escape. |
| `Compare` | `eq`, `ne`, `lt`, `le`, `gt`, `ge`. Both operands have the same type; ordering is supported only for integers. Comparisons are constraints, not variable declarations or finite-range generators. |
| `Project` | Declare variables, select assignments satisfying a formula, then project an ordered list of fields into an **unordered set of tuples**. Duplicate witnesses cannot duplicate the projected answer. Unprojected variables act as existential witnesses. |
| `Boolean` | Evaluate a closed formula. Variables must be introduced by `Exists`; there are no implicit free variables. False is relative to this finite interpretation only. |

Primitive types are **entity, string, integer and boolean**. No decimal, date/time, null, optional value, RDF term or conversion placeholder exists. Strings compare exactly. Entity equality compares source and key. Boolean and integer values remain distinct, including IR object equality and hashing: `Literal(True)` is not the integer literal `1`.

Every declared variable must occur in a positive relation within its lexical scope, possibly inside a correlated nested existential. A comparison alone cannot constrain an otherwise unbounded variable to a finite answer domain. Duplicate declarations, variable shadowing, unknown variables, incompatible types, escaped existential variables, duplicate projected fields and unused signatures are rejected. Disjoint sibling scopes may reuse variable names. Renaming bound variables consistently preserves meaning.

The same-source rule rejects entity constants from a different source; it does not implement an authorization service. The test evaluator additionally requires exact fixture/view equality. Cross-source identity mappings are absent.

## Interpretation origin and missing requirements

Every formula and answer expression has an origin span, measured in Python/Unicode character indices, not UTF-8 bytes. Spans must be nonempty and within the original question. Origin is a **claimed attribution**: structural validation cannot prove that a sentence actually states a constraint. There is no natural-language interpreter in Stage 1.

Requirements are derived from the actual tree:

- Every relation occurrence needs a `relation_binding`.
- Every entity constant occurrence needs `entity_identity` evidence.
- Every expression tagged `inferred` additionally needs its `interpretation` settled.

A requirement's target is a deterministic structural path in that intent, such as `answer.where.items[1]` or `answer.where.items[1].arguments.organism`. These paths are revision-local; editing an intent requires recalculating its requirements. Repeated uses can produce separate obligations at separate paths. A later resolver may share supporting evidence without dropping occurrence-specific context.

There is deliberately no `resolved` flag, evidence lookup, profile, `GroundedPlan`, proof object or readiness token. All emitted requirements remain open. A relation declaration establishes the signature the proposal expects, not that a predicate/path exists or has the intended meaning. An evidence reference is only a scoped address. **Successful validation does not establish grounding or permit execution.**

The test-only evaluator supplies an explicit finite interpretation to test logical meaning. It does not discharge production requirements. Its empty results, entity keys and fixture relations are not observations about GlyCosmos or any live knowledge source.

## Synthetic fixtures and reference evaluator

[Fixture questions and rationale](../tests/fixtures/QUESTIONS.md) specify authored expected meanings and counterexamples. These are manually specified test expectations reviewed against the fixture during implementation, not a claim of domain-expert validation.

- [Primary graph](../tests/fixtures/graph.json): population membership, direct and contextual organism relations, duplicate witnesses, ambiguous labels, typed values, absent explicit type declarations and deliberately false ontology notes.
- [Counterexample graph](../tests/fixtures/counterexample.json): the same entity identifiers have different direct/contextual answers. A shortcut based on identifier spelling fails.
- [Reference evaluator](../tests/reference.py): enumerates finite typed assignments and evaluates logical formulas. This is intentionally a small, slow **test-only** definition of meaning, not a production join engine or compiler.
- [Authored intents](../tests/examples.py): typed examples, with relation signatures declared independently from fixture contents. No natural-language parsing or signature inference is hidden in these helpers.

## Test results and exit criteria

The final Stage 1 suite has **43 tests passing, zero failures/errors** on the available Python 3.13 / Pydantic 2.11.4 environment. Parameterized subcases are not counted as extra tests. No network or local server is required. Other supported Python versions and wheel installation were not tested in this stage.

Reproduce from this workspace root using the existing environment:

```sh
PYTHONPATH=ariadne/src .build-venv/bin/python -m unittest discover -s ariadne/tests -v
```

For an independently installed Ariadne checkout, run `python -m unittest discover -s tests -v` from its root after installing the package and dependency.

| Stage 1 exit criterion | Status / evidence |
| --- | --- |
| Every admitted operator has explicit semantics and a discriminating case | **Pass.** Unary membership vs explicit type, named relation direction, correlated conjunction/existence, all six comparison boundaries, tuple projection and true/false closed formulas. |
| Binding, type and scope errors fail before evaluation | **Pass.** Invalid declarations, unbound/escaped variables, shadowing, range restriction, wrong roles/types, source/view mismatch and unsupported scalar coercions are covered. |
| Unsupported operators fail closed | **Pass.** Disjunction, non-existence, universal quantification, aggregation, optional, lambda, raw SPARQL/tool calls and future answer modifiers are rejected. |
| Ambiguous labels, duplicate witnesses, direct/contextual paths, absent types, misleading ontology | **Pass.** Primary and counterexample fixtures retain these distinctions and expected results. |
| Intent provenance and missing requirements are explicit | **Pass.** Required spans, inferred attribution and derived unresolved relation/entity/interpretation obligations are tested. |
| Small test-only reference evaluator independent of compilation | **Pass.** Assignment enumeration defines the admitted finite semantics; no production evaluator or backend exists. |
| Source/view and evidence references without authorization service | **Pass.** Scoped references preserve identity distinctions and stay explicitly non-authoritative. |
| Stop before Stage 2 | **Pass.** No compilation, execution, storage, admission or model/provider interfaces were added. |

## Reductions and implementation findings before Stage 2

1. **Merge `TypeIs` into unary `Relation`.** A population need not equal an explicit class assertion. The fixture proves the distinction without a second AST node or special class-grounding requirement. Keep this reduction when compiling.
2. **Merge `Select` into `Project`.** Root variable declarations, predicate and output fields suffice. A separate selection tree and configurable distinct flag would add states with no Stage 1 use. Projection is distinct by definition.
3. **Keep IR and structural validation in one module.** At 254 physical lines, splitting `types.py`, `validation.py` and protocol modules would spread one small contract. Split only when later responsibilities actually arrive.
4. **Use two functions, not a validator service or interface.** No swappable validator, factory, generic registry or error hierarchy is needed to satisfy these invariants.
5. **Keep requirements derived and unresolved.** No model-supplied requirement list, per-node IDs, lifecycle statuses or independent resolution table is needed yet. Before Stage 2, add only the actual evidence boundary needed to admit manually grounded plans.
6. **Reduce provenance to what can be represented now.** Original question plus stated/inferred spans and separately scoped evidence references suffice. User decisions, domain-rule versions, snapshots, acquisition timestamps, provider tokens and discovery lifecycle are later concerns, not empty fields.
7. **Separate structural success from semantic authority in names and APIs.** A parsed `Intent` is not a `GroundedPlan`. A successful test evaluation is not permission to execute against a source.
8. **Preserve scalar identity explicitly.** A concrete check found that default Pydantic/Python equality collapsed boolean `True` and integer `1`. A small literal equality/hash override and regression test now preserve the typed contract. Stage 2 must not normalize these distinctions away in its compiler or evidence.
9. **Reconcile the architecture's early aggregate language with the staged plan.** The first compiler should implement only this tested Stage 1 subset. Negation/counts belong to the later stage already named in the implementation plan. Min/max, sum/mean, universal quantification and disjunction remain unimplemented until justified by a separate contract and tests.

Deferred meanings are recorded, not encoded as placeholder classes: negation would mean no matching record in an explicit observed scope; universal quantification would require an explicit finite domain and adequate completeness; aggregates would require explicit input population and multiplicity. None can be deserialized as an accepted Stage 1 expression.
