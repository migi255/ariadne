"""Render Ariadne E1 graph profiles as an appendable MIE section (evaluation tooling; system python3 with PyYAML).

    profiles_context.py SUMMARY.json OUT.yaml [--inventory-only]

Reads the profiles an explore.py run recorded and writes a top-level `ariadne_graph_profiles` YAML block that keeps
every evidence limitation. It is appended to an MIE text unchanged; it never rewrites the MIE.

With --inventory-only it writes a `graph_inventory` block instead: the same graphs in the same order, and nothing
about their content. That is the round-3 control: it separates knowing which graphs are authorized from the
structural detail of the profiles.
"""

import json
import sys

import yaml

NOTE = ("Ariadne E1 structural profiles of the authorized graphs, from bounded probes on 2026-10-14. Every profile is "
        "SAMPLED, not exhaustive: an engine-order triple prefix, instance samples of one observed class and a short "
        "structural walk. Counts are observations in those probes, not frequencies. Anything not listed is unknown, "
        "not absent. Object and subject forms (IRI namespaces, literal datatypes with a coarse shape) are observations, "
        "not mappings, equivalences or joins; relationships between graphs need their own evidence.")


def render(summary):
    graphs = []
    for p in summary["profiles"]:
        if p.get("error"):
            continue
        graphs.append({
            "graph": p["profile"], "coverage": p["evidence"], "statement": p["statement"], "limits": p["limits"],
            "classes": [{"class": c, "observations": n} for c, n in p["classes"]],
            "subject_forms": [{"form": f, "observations": n} for f, n in p["subject_forms"][:12]],
            "predicates": [{"predicate": pred, "observations": n,
                            "object_forms": [f"{form} ({count})" for form, count in forms]}
                           for pred, n, forms in p["predicates"]]})
    return {"ariadne_graph_profiles": {"note": NOTE, "graphs": graphs}}


INVENTORY_NOTE = "The authorized graphs of this endpoint, as of 2026-10-14. This list names the graphs only; it says nothing about their content."


def render_inventory(summary):
    """Only the graph IRIs the profiles cover, so the control gets B's inventory and none of its structure."""
    return {"graph_inventory": {"note": INVENTORY_NOTE,
                                "graphs": [p["profile"] for p in summary["profiles"] if not p.get("error")]}}


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[3:] not in ([], ["--inventory-only"]):
        raise SystemExit(__doc__)
    summary = json.load(open(sys.argv[1], encoding="utf-8"))
    block = render_inventory(summary) if sys.argv[3:] else render(summary)
    text = yaml.safe_dump(block, sort_keys=False, allow_unicode=True, width=120)
    open(sys.argv[2], "w", encoding="utf-8").write(text)
    print(f"{len(next(iter(block.values()))['graphs'])} graphs, {len(text)} characters")
