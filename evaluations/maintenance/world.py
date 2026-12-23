"""Controlled before/after RDF datasets for the documentation-maintenance study (evaluation tooling).

    world.py OUTDIR      writes before.nq, after.nq (sorted N-Quads) and change.json, byte-identical for the fixed seed

A synthetic scholarly knowledge base, "ResearchKB", with no connection to any real resource. Six named graphs:
people, orgs, venues, publications, grants and, after the change, contributions.

The change ("contribution model migration") is the kind real knowledge bases make when they add roles and
author order: the direct publication -> person link (dcterms:creator, in the publications graph) is removed, and
each link becomes a contribution record in a new contributions graph, with an agent, a role and, for authors, a
position. Editors of some publications, previously not recorded, appear as contributions with the role Editor.
Nothing else changes.
"""

import json
from pathlib import Path
import random
import sys

from rdflib import Dataset, Literal, Namespace, RDF, URIRef, XSD
from rdflib.namespace import DCTERMS

BASE = "http://kb.example.org/"
KB = Namespace(BASE + "vocab#")
SCHEMA = Namespace("https://schema.org/")
GRAPH = {name: URIRef(f"{BASE}graph/{name}") for name in ("people", "orgs", "venues", "publications", "grants", "contributions")}
SEED = 20261015
FIRST = ("Aiko Ben Carla Dmitri Elena Farid Grace Hiro Ines Jonas Kenji Lena Mateo Nadia Omar Priya Quentin Rosa Sven "
         "Tomas Uma Viktor Wen Ximena Yusuf Zoe").split()
LAST = ("Abe Bauer Costa Dubois Eriksen Fischer Garcia Haddad Ito Jensen Kowalski Larsen Moreau Novak Okafor Petrov "
        "Quinn Rossi Sato Tanaka Ueda Varga Weber Xu Yamada Zimmer").split()
TOPICS = ("graph learning", "protein folding", "soil microbiomes", "query optimization", "coral reefs", "sparse coding",
          "urban mobility", "ice cores", "dark matter", "speech synthesis", "glacier dynamics", "federated search")
COUNTRIES = ("JP", "DE", "FR", "US", "BR", "IN", "KE", "SE")


def build():
    rng = random.Random(SEED)
    before, after = Dataset(), Dataset()
    both = lambda graph, *triple: [d.graph(GRAPH[graph]).add(triple) for d in (before, after)]
    orgs = [URIRef(f"{BASE}org/O{i:03d}") for i in range(50)]
    for i, org in enumerate(orgs):
        both("orgs", org, RDF.type, SCHEMA.Organization)
        both("orgs", org, SCHEMA.name, Literal(f"{rng.choice(LAST)} {rng.choice(('University', 'Institute', 'Laboratory'))} {i}"))
        both("orgs", org, SCHEMA.addressCountry, Literal(rng.choice(COUNTRIES)))
        both("orgs", org, KB.rorId, Literal(f"0{rng.randrange(16**6):06x}"))
    people = [URIRef(f"{BASE}person/P{i:04d}") for i in range(400)]
    for i, person in enumerate(people):
        both("people", person, RDF.type, SCHEMA.Person)
        both("people", person, SCHEMA.name, Literal(f"{rng.choice(FIRST)} {rng.choice(LAST)}"))
        both("people", person, KB.orcid, Literal(f"0000-0002-{rng.randrange(10000):04d}-{rng.randrange(10000):04d}"))
        both("people", person, SCHEMA.affiliation, rng.choice(orgs))
    venues = [URIRef(f"{BASE}venue/V{i:02d}") for i in range(30)]
    kinds = {}
    for i, venue in enumerate(venues):
        kinds[venue] = "conference" if i % 3 == 0 else "journal"
        both("venues", venue, RDF.type, KB.Venue)
        both("venues", venue, SCHEMA.name, Literal(f"{'Proceedings of ' if kinds[venue] == 'conference' else 'Journal of '}"
                                                   f"{TOPICS[i % len(TOPICS)].title()} {i}"))
        both("venues", venue, KB.venueType, Literal(kinds[venue]))
    publications = [URIRef(f"{BASE}work/W{i:05d}") for i in range(1200)]
    contributions = after.graph(GRAPH["contributions"])
    for i, work in enumerate(publications):
        venue = rng.choice(venues)
        both("publications", work, RDF.type, KB.Publication)
        both("publications", work, DCTERMS.title, Literal(f"On {rng.choice(TOPICS)}: study {i}"))
        both("publications", work, KB.year, Literal(rng.randrange(2015, 2026), datatype=XSD.integer))
        both("publications", work, KB.publishedIn, venue)
        authors = rng.sample(people, rng.choice((1, 2, 2, 3, 3, 3, 4, 5, 6)))
        for position, person in enumerate(authors, 1):
            before.graph(GRAPH["publications"]).add((work, DCTERMS.creator, person))
            record = URIRef(f"{BASE}contribution/W{i:05d}-{position}")
            for triple in ((record, RDF.type, KB.Contribution), (record, KB.contributionTo, work), (record, KB.agent, person),
                           (record, KB.role, KB.Author), (record, KB.position, Literal(position, datatype=XSD.integer))):
                contributions.add(triple)
        if kinds[venue] == "conference" and rng.random() < 0.25:
            editor = rng.choice([p for p in people if p not in authors])
            record = URIRef(f"{BASE}contribution/W{i:05d}-E")
            for triple in ((record, RDF.type, KB.Contribution), (record, KB.contributionTo, work), (record, KB.agent, editor),
                           (record, KB.role, KB.Editor)):
                contributions.add(triple)
    for i in range(150):
        grant = URIRef(f"{BASE}grant/G{i:04d}")
        both("grants", grant, RDF.type, KB.Grant)
        both("grants", grant, KB.grantNumber, Literal(f"KB-{rng.randrange(100000):05d}"))
        both("grants", grant, KB.funder, rng.choice(orgs))
        for work in rng.sample(publications, rng.randrange(1, 5)):
            both("grants", grant, KB.funds, work)
    return before, after


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    before, after = build()
    for name, data in (("before", before), ("after", after)):
        lines = sorted(line for line in data.serialize(format="nquads").splitlines() if line.strip())
        (out / f"{name}.nq").write_text("\n".join(lines) + "\n", encoding="utf-8")
    sizes = lambda d: {str(g.identifier): len(g) for g in d.graphs() if len(g)}
    (out / "change.json").write_text(json.dumps({
        "name": "contribution model migration",
        "removed": {"graph": str(GRAPH["publications"]), "predicate": str(DCTERMS.creator)},
        "added": {"graph": str(GRAPH["contributions"]), "class": str(KB.Contribution),
                  "predicates": [str(KB.contributionTo), str(KB.agent), str(KB.role), str(KB.position)],
                  "roles": [str(KB.Author), str(KB.Editor)]},
        "unchanged_graphs": [str(GRAPH[g]) for g in ("people", "orgs", "venues", "grants")],
        "triples": {"before": sizes(before), "after": sizes(after)}}, indent=2) + "\n")
    print(json.dumps({"before": sum(sizes(before).values()), "after": sum(sizes(after).values())}))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
