# Ariadne

Ariadne is an AI-assisted knowledge graph investigation system for discovering, validating, and reusing evidence-backed structural knowledge across RDF and SPARQL data sources. It is independent research software at version 0.1.0.dev0, prepared for private evaluation as an optional development and investigation tool. It can be used independently of any production application or maintenance workflow.

A query can return plausible rows while missing a graph, using an incomplete relationship path, or joining the wrong identifiers. Ariadne retains findings about how a source is structured, together with the observations and limits that justify their reuse. A stored finding can guide a different query and be withheld when its support changes. A cached response preserves one result, a schema describes intended structure, and a query recipe specifies one procedure.

## How it works

1. The runtime admits bounded probes inside a configured source view and records their execution receipts.
2. Validators derive structural findings with graph scope and evidence strength. SQLite stores the findings, supporting receipts, and dependencies.
3. Eligibility checks consider scope, supporting evidence, freshness, contradictions, and revocation. The runtime can withhold a previously usable finding.
4. A versioned [knowledge package](docs/KNOWLEDGE_PACKAGE.md) exposes eligible findings and their limits. SPARQL lint and advisory tools can use the evidence without executing the proposed query.

In Ask, a model proposes a typed intent. The runtime grounds it against a curated profile, compiles and admits the query, and validates the response. Scientific interpretation has separate evidence and authority requirements. See the [implementation overview](docs/STRUCTURAL_KNOWLEDGE.md) and the [historical architecture design](docs/ARCHITECTURE.md).

## Install and run the offline demonstration

From a source checkout, use Python 3.13 for the reference workflow. The package declares Python 3.11 or newer and depends on Pydantic and RDFLib.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/ariadne --help
.venv/bin/python -m unittest discover -s tests -p 'test_m1c_evaluation.py' -v
```

Once dependencies are installed, the demonstration runs offline without a model account. It compares persistent reuse, fresh discovery with no memory, naive reuse, and static guidance against independently generated fixture expectations. It moves a relationship between graphs and checks whether the consumer rediscovers it or reuses a stale route.

Read the [M1c methodology and historical results](docs/M1C_EVALUATION.md), including the ambiguity-safety addendum. A full run can write a separate report using `.venv/bin/python evaluations/m1c/run.py local-m1c-report.json`. The runner writes beside itself under `evaluations/m1c/`. Use a new filename to preserve the historical results. The [synthetic drift companion](evaluations/maintenance/FEASIBILITY-DRIFT.md) has an additional PyYAML requirement and illustrates limitations.

## Interfaces

- **Python Core:** local RDF, graph occurrence and neighborhood inspection, bounded bridge discovery, graph profiling, limited supplied-claim auditing, and evidence persistence.
- **CLI:** inspect and export receipts, produce knowledge packages, lint and advise on SPARQL, and check or start a configured deployment. Use `ariadne --help`.
- **Optional Ask UI:** uses a curated RDF profile and an OpenAI-compatible model service. The model can run locally. A model URL and name are required; credentials depend on the service. The [example deployment profile](profiles/deployment.example.toml) documents configurable services. For a local RDF fixture with a compatible model running on loopback:

```sh
.venv/bin/python -m ariadne.web --graph tests/fixtures/source.nt \
  --profile profiles/synthetic.json --artifacts ./query-artifacts \
  --model-url http://127.0.0.1:8080/v1 --model YOUR_MODEL
```

## Evaluation and architecture

Start with [the evaluation guide](docs/EVALUATION_GUIDE.md) for implemented interfaces, source and test references, the retained evidence, and the limitations relevant to an independent research investigation. The [project charter](docs/PROJECT_CHARTER.md) defines the approved intent; the [implementation plan](docs/IMPLEMENTATION_PLAN.md) and [architecture](docs/ARCHITECTURE.md) contain historical milestones and proposals. The [deployment guide](docs/DEPLOYMENT.md) covers the optional UI and configured services.

## Preview limits

Bridge findings provide candidate routes and carry evidence for tested anchors. A witness does not establish completeness, and prior graph evidence does not cover additional graphs. Remote freshness indicators can signal change or expiry; a matching indicator does not prove unchanged content. Autonomous remote Explore remains gated. Run the UI on loopback or behind upstream access controls. See [the full limits](docs/LIMITATIONS.md).

The deterministic evaluation supports claims about the learning mechanism on its fixtures. Historical live-resource studies were exploratory, with limited repetitions. Their full reports and raw evidence are retained locally pending redistribution clearance. Four historical advice regressions are retained and skipped when the original evidence packages are absent. Synthetic advice, graph-scoping, bridge, inventory, coverage and export tests are included.

## License and security

Original Ariadne work is available under the [MIT License](LICENSE). Its dependencies are distributed under their own licenses. See [security reporting](SECURITY.md).
