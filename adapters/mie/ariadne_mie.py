"""Thin TogoMCP MIE v3 projection of an Ariadne Knowledge Package (format 1.x); outside Ariadne's core.

Reads only the package JSON; imports nothing from Ariadne. Emits MIE `examples` items and
`id_join_map.same_endpoint_joins` entries, either as a supplement or merged as text into an existing,
curated MIE file whose content and comments are preserved. Uses only keys MIE v3 defines
(TogoMCP docs/MIE_v3_spec.md at commit 847a90a). See docs/MIE_PROJECTION.md.

    python adapters/mie/ariadne_mie.py PACKAGE.json [--merge CURATED.yaml] [--report]
"""

import json
import re
import sys

_IRI = re.compile(r'^[^\s<>"{}|^`\\]+$')


def _q(text):
    """A YAML double-quoted scalar (JSON string syntax is valid YAML) and a valid SPARQL string literal."""
    return json.dumps(text, ensure_ascii=False)


def _block(text, indent):
    return "".join(" " * indent + line + "\n" for line in text.rstrip("\n").split("\n"))


def _example(finding, path, number, occurrences, package):
    """One verified-style example pinned to one witnessed graph combination; structure only, never meaning."""
    s, hops = finding["structure"], finding["structure"]["hops"]
    nodes = ["?from"] + [f"?k{i}" for i in range(1, len(hops))] + ["?to"]
    patterns, mapped = [], []
    for i, (hop, graphs) in enumerate(zip(hops, path["graphs"])):
        if not graphs or not all(_IRI.match(x) for x in graphs + [hop["predicate"]]):
            return None
        start, after = nodes[i], []
        if hop.get("convert"):  # The operator-configured value map, exactly as Ariadne's witness plans applied it.
            start, scheme, to = f"?c{i}", hop["convert"]["scheme"], hop["convert"]["to"]
            prefix = _q(scheme["prefix"])
            mapped.append(f"hop {i + 1} starts from the {to} form of {nodes[i]} under the configured {scheme['name']} value map")
            if to == "iri":
                patterns += [f"FILTER(isLiteral({nodes[i]}))", f"BIND(IRI(CONCAT({prefix}, STR({nodes[i]}))) AS {start})"]
            elif i:
                patterns += [f"FILTER(isIRI({nodes[i]}) && STRSTARTS(STR({nodes[i]}), {prefix}))",
                             f"BIND(STRAFTER(STR({nodes[i]}), {prefix}) AS {start})"]
            else:  # ?from is unbound in an open query, so it is derived from the plain literal the hop matched.
                after = [f"FILTER(isLiteral({start}) && datatype({start}) = <http://www.w3.org/2001/XMLSchema#string>)",
                         f"BIND(IRI(CONCAT({prefix}, STR({start}))) AS {nodes[0]})"]
        a, b = (start, nodes[i + 1]) if hop["direction"] == "out" else (nodes[i + 1], start)
        triple = f"{a} <{hop['predicate']}> {b} ."
        patterns.append(f"GRAPH <{graphs[0]}> {{ {triple} }}" if len(graphs) == 1 else
                        f"VALUES ?g{i + 1} {{ {' '.join(f'<{g}>' for g in graphs)} }} GRAPH ?g{i + 1} {{ {triple} }}")
        patterns += after
    guards = ([(nodes[0], s["from_scheme"]["prefix"])] + [(nodes[g["after_hop"]], g["prefix"]) for g in s["guards"]]
              + [(nodes[-1], s["to_scheme"]["prefix"])])
    sparql = ("SELECT DISTINCT ?from ?to WHERE {\n" + "".join(f"  {p}\n" for p in patterns)
              + "".join(f"  FILTER(STRSTARTS(STR({v}), {_q(prefix)}))\n" for v, prefix in guards)
              + "}\nORDER BY ?from ?to\nLIMIT 100\n")
    names = (s["from_scheme"]["name"], s["to_scheme"]["name"])
    date = finding["provenance"]["observed_at"][:10]
    elsewhere = [i + 1 for i, (hop, graphs) in enumerate(zip(hops, path["graphs"])) if set(hop["graphs"]) - set(graphs)]
    teaches = (f"{finding['evidence']['statement']} Each hop is pinned to the graph that witnessed it in the same result "
               "row" + (f"; the predicates of hops {', '.join(map(str, elsewhere))} also occur in other graphs, where this join was not "
                        "witnessed" if elsewhere else "") + "."
               + (" Keep the namespace filters on " + ", ".join(f"{nodes[g['after_hop']]} ({g['prefix']})" for g in s["guards"])
                  + " together: near-miss runs without the whole set reached additional targets for tested anchors; no "
                  "single filter was shown to matter on its own." if s["guards"] else "")
               + (" Value maps: " + "; ".join(mapped) + ". Each is a configured identifier rule, confirmed only where the "
                  "witnessed joins used the converted value, not an identity established elsewhere." if mapped else "")
               + " Structure only: no meaning was approved for this route, so it is not an established biological relationship.")
    # Every trap is a falsifiable claim carrying a runnable check (MIE v3 sections 3.6 and 4.1). The guard-set
    # observation holds for the tested anchors only, which no endpoint-wide check can settle, so it is
    # explanation in `teaches` (not scanned for checks), never an unchecked trap.
    traps = []
    for i, hop in enumerate(hops):
        if hop["predicate"] in (h["predicate"] for h in hops[:i]):
            continue  # One fact, one place (MIE v3 section 4.2).
        occurrence = occurrences.get(hop["predicate"])
        absent = sorted(set(occurrence["evidence"]["scope"]["graphs"]) - set(occurrence["structure"]["graphs"])) if occurrence else []
        if absent and all(_IRI.match(g) for g in absent) and set(path["graphs"][i]) <= set(occurrence["evidence"]["scope"]["graphs"]):
            # One GRAPH <iri> block per graph: the same check without a graph variable, so gateways that
            # admit only pinned graphs (and no FROM NAMED) can run it.
            query = ("SELECT ?s WHERE { " + " UNION ".join(f"{{ GRAPH <{g}> {{ ?s <{hop['predicate']}> ?o }} }}" for g in absent)
                     + " } LIMIT 1")
            say = f"{hop['predicate']} does not occur in {', '.join(absent)}; pinning it there returns nothing."
            checked = occurrence["provenance"]["observed_at"][:10]
            traps.append(f"say: {_q(say)}\n  check:\n    kind: absent\n    date: {_q(checked)}\n    query: {_q(query)}")
    source, (start, target) = package["source"], (s["from_scheme"]["prefix"], s["to_scheme"]["prefix"])
    intent = f"Cross-graph route from {names[0]}-scheme to {names[1]}-scheme IRIs discovered by Ariadne"
    question = f"Which {target} IRIs does the recorded route reach from {start} IRIs?"
    text = (f"# Ariadne-derived, structural only: bridge {finding['id']}, source {source['source']}/{source['view']} revision "
            f"{source['revision']}, freshness {finding['freshness']['state']} when assessed. A snapshot, not a guarantee.\n"
            f"- id: ariadne_route_{finding['id'][:12]}_{number}\n"
            f"  intent: {_q(intent)}\n  question: {_q(question)}\n"
            f"  complexity: advanced\n  sparql: |\n{_block(sparql, 4)}"
            f"  verified: {{min_rows: {path['runs']}, date: {_q(date)}}}\n  teaches: {_q(teaches)}\n"
            + ("  traps_avoided:\n" + "".join(_block("- " + t, 4) for t in traps) if traps else ""))
    join = (f"ariadne_{names[0]}_to_{names[1]}_{finding['id'][:12]}",
            " then ".join((f"value map {h['convert']['scheme']['name']} to {h['convert']['to']} then " if h.get("convert") else "")
                          + f"{h['predicate']} ({h['direction']})" for h in hops)
            + f" — Ariadne example ariadne_route_{finding['id'][:12]}_*; {finding['evidence']['class']} "
              f"{finding['evidence']['sample'][0]} of {finding['evidence']['sample'][1]} tested anchors; structural only")
    return text, join


def project(package):
    """Examples and joins from guidance-eligible bridges with witnessed paths, and what was not projected, with why."""
    if package.get("format") != "ariadne-knowledge-package" or str(package.get("version", "")).split(".")[0] != "1":
        raise ValueError("Not an Ariadne knowledge package of format major version 1")
    occurrences = {f["structure"]["predicate"]: f for f in package["findings"] if f["kind"] == "occurrence"
                   and f["evidence"]["class"] == "exhaustive" and f["guidance"]["eligible"]}
    examples, joins, skipped = [], {}, []
    for finding in package["findings"]:
        if finding["kind"] == "profile":
            skipped.append((finding["id"], "graph profile: observations for consumers that read the package; not an MIE example"))
        elif finding["kind"] == "path":
            skipped.append((finding["id"], "path Finding in one local plain graph; it cannot be pinned to endpoint graphs"))
        elif finding["kind"] == "bridge" and not finding["guidance"]["eligible"]:
            skipped.append((finding["id"], "not safe as an answer route: " + "; ".join(finding["guidance"]["reasons"])))
        elif finding["kind"] == "bridge" and not finding.get("witnessed_paths"):
            skipped.append((finding["id"], "no per-hop witnessed graphs (package format 1.0); hop graphs are only possible locations"))
        elif finding["kind"] == "bridge":
            for number, path in enumerate(finding["witnessed_paths"], 1):
                made = _example(finding, path, number, occurrences, package)
                if made is None:
                    skipped.append((finding["id"], "graph or predicate IRI cannot be written safely"))
                    continue
                examples.append(made[0])
                joins[made[1][0]] = made[1][1]
    skipped += [(w["id"], f"withheld ({w['kind']}): " + "; ".join(w["reasons"])) for w in package["withheld"]]
    skipped += [(i["id"], "meaning is realized by a local path Finding, which is not projected") for i in package["interpretations"]]
    return {"examples": examples, "joins": sorted(joins.items()), "skipped": [{"id": i, "reason": r} for i, r in skipped]}


def _joins(joins, indent):
    return "".join(" " * indent + f"{key}: {_q(value)}\n" for key, value in joins)


def supplement(projection):
    """A fragment for merging into an existing MIE v3 file; not a complete MIE on its own."""
    return ("# Ariadne MIE v3 supplement: merge into an existing MIE file (not a complete MIE).\nexamples:\n"
            + "".join(_block(e, 2) for e in projection["examples"])
            + "id_join_map:\n  same_endpoint_joins:\n" + _joins(projection["joins"], 4))


def merge(curated, projection):
    """Insert the projection into a curated MIE v3 file as text, so its content and comments stay unchanged."""
    lines = curated.splitlines(keepends=True)
    if not re.search(r"(?m)^mie_spec:\s*3\s*(#.*)?$", curated):
        raise ValueError("Only MIE files with mie_spec: 3 can be merged")
    if any(f"- id: {e.split('- id: ', 1)[1].split(chr(10), 1)[0]}" in curated for e in projection["examples"]):
        raise ValueError("This projection is already merged")
    def section(key):
        start = next((i for i, line in enumerate(lines) if re.match(rf"^{key}:\s*(#.*)?$", line)), None)
        if start is None:
            raise ValueError(f"No block-style top-level `{key}:` section")
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"^[A-Za-z_]+:", lines[i])), len(lines))
        while end - 1 > start and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
            end -= 1  # Blank lines and column-0 comments before the next key belong to it.
        return start, end
    start, end = section("id_join_map")
    sub = next((i for i in range(start + 1, end) if re.match(r"^  same_endpoint_joins:\s*(#.*)?$", lines[i])), None)
    if sub is None:
        lines[start + 1:start + 1] = ["  same_endpoint_joins:\n" + _joins(projection["joins"], 4)]
    else:
        last = next((i for i in range(sub + 1, end) if lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) <= 2), end)
        while last - 1 > sub and not lines[last - 1].strip():
            last -= 1
        lines[last:last] = [_joins(projection["joins"], 4)]
    start, end = section("examples")
    lines[end:end] = ["\n" + "".join(_block(e, 2) for e in projection["examples"])]
    return "".join(lines)


def main(argv):
    if not argv or argv[0].startswith("-"):
        raise SystemExit(__doc__)
    with open(argv[0], encoding="utf-8") as handle:
        projection = project(json.load(handle))
    if "--report" in argv:
        print(json.dumps({k: projection[k] for k in ("joins", "skipped")}, ensure_ascii=False, indent=2))
    elif "--merge" in argv:
        with open(argv[argv.index("--merge") + 1], encoding="utf-8") as handle:
            print(merge(handle.read(), projection), end="")
    else:
        print(supplement(projection), end="")


if __name__ == "__main__":
    main(sys.argv[1:])
