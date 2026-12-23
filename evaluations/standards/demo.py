"""Executable demonstration of the D1 first slice on the synthetic standards fixture (offline, deterministic).

    .venv/bin/python evaluations/standards/demo.py [OUT.json]

Three scenarios, each with a fresh evidence store: rich metadata with planted errors, graph names only, and no
metadata. Prints a Markdown report of verdicts, the planted discrepancies with their evidence, gaps, queries and
time, and checks every verdict against the fixture's constructed ground truth.
"""

import collections
import json
from pathlib import Path
import sys
import tempfile
import time

from fixture import ATTRIBUTION, AUTHORIZED, EXPECTED, PARTIAL, RICH, VIEW, dataset, key

from ariadne.claims import audit
from ariadne.evidence import EvidenceStore
from ariadne.package import knowledge_package
from ariadne.sparql import LocalDatasetSource

SCENARIOS = (("rich metadata, with planted errors", RICH), ("graph names only (Service Description)", PARTIAL),
             ("no metadata", None))


def run(document, folder):
    store = EvidenceStore(Path(folder) / "evidence.sqlite")
    source = LocalDatasetSource(VIEW, dataset(), AUTHORIZED)
    started = time.perf_counter()
    result = audit(source, store, document, attribution=ATTRIBUTION)
    seconds = time.perf_counter() - started
    package = knowledge_package(store, source)
    store.close()
    return result, source.query_count, seconds, package


def main(out=None):
    lines, record = [], {}
    for name, document in SCENARIOS:
        with tempfile.TemporaryDirectory() as folder:
            result, queries, seconds, package = run(document, folder)
        claims = result["claims"]
        verdicts = collections.Counter(c.verdict for c in claims)
        wrong = [key(c) for c in claims if document is RICH and EXPECTED.get(key(c)) != c.verdict]
        undocumented = {g["graph"]: g for g in result["gaps"]}
        lines += [f"## {name}", "",
                  f"- Claims read: {len(claims)}; verdicts: " + ", ".join(f"{v} {n}" for v, n in sorted(verdicts.items())),
                  f"- Queries: {queries} (claim checks and profiling); wall time {seconds:.2f} s",
                  f"- Listed in the package: {len(package['audit']['claims'])}; omitted as out of scope: {package['audit']['omitted']}",
                  "- Undocumented observations: " + "; ".join(
                      f"{g.split(':')[-1]} ({u['evidence']}): {len(u['predicates'])} predicates, {len(u['classes'])} classes"
                      for g, u in undocumented.items())]
        if document is RICH:
            lines.append(f"- Verdicts matching the constructed ground truth: {len(claims) - len(wrong)} of {len(claims)}")
            lines += ["", "| Claim | Vocabulary | Verdict | Evidence | Reason |", "|---|---|---|---|---|"]
            for c in claims:
                if c.verdict in ("contradicted", "unestablished") or c.claim == "graph_present" and c.verdict == "not_checkable":
                    what = f"{c.claim} {c.term or ''} {c.value or ''} in {', '.join(g.split(':')[-1] for g in c.graphs) or 'scope'}"
                    lines.append(f"| {' '.join(what.split())} | {c.vocabulary} | {c.verdict} | {c.evidence} | {c.reason} |")
        lines.append("")
        record[name] = {"claims": len(claims), "verdicts": dict(verdicts), "queries": queries, "seconds": round(seconds, 3),
                        "mismatches": [list(k) for k in wrong], "gaps": result["gaps"]}
    print("\n".join(lines))
    if out:
        Path(out).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return 1 if any(r["mismatches"] for r in record.values()) else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
