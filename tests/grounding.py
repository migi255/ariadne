"""Trusted, authored fixture mapping. Never inferred from the production compiler."""
from pathlib import Path

from rdflib import Graph, RDF

from ariadne.sparql import GroundedPlan, RelationBinding

NS = "urn:fixture:"
PATTERNS = {
    "glycan": (("?member", NS + "memberOf", NS + "GlycanPopulation"),),
    "explicit_type": (("?subject", str(RDF.type), "?class"),),
    "organism": (("?subject", NS + "organism", "?organism"),),
    "recorded_in": (("?subject", NS + "recordedIn", "?record"),),
    "record_organism": (("?record", NS + "recordOrganism", "?organism"),),
    "label": (("?subject", NS + "label", "?text"),),
    "mass": (("?subject", NS + "mass", "?value"),),
    "reviewed": (("?subject", NS + "reviewed", "?value"),),
}
KEYS = ("direct", "contextual", "shared", "untyped", "misleading", "human", "mouse",
        "impostor", "r1", "r2", "r3", "GlycanClass", "absent")


def graph():
    # Fixed local file with canonical lexical forms; not an endpoint or RDF downloader.
    return Graph().parse(data=(Path(__file__).parent / "fixtures/source.nt").read_text(), format="nt")


def grounded(intent):
    return GroundedPlan(intent=intent,
                        relations=tuple(RelationBinding(signature=s, triples=PATTERNS[s.name])
                                        for s in intent.signatures),
                        entities=tuple((key, NS + key) for key in KEYS),
                        basis="Authored finite fixture interpretation; source.nt and QUESTIONS.md. "
                              "These exact signatures, identity mappings and intent are manually asserted, "
                              "not inferred from labels or schema declarations.")
