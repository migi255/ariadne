"""Synthetic standards-rich fixture for supplied-claim checks; every expected verdict holds by construction.

Four authorized graphs and one unauthorized graph, with domain-neutral names:
- people: 30 persons (type, name, age, worksFor) plus 3 undocumented internalNote triples: 123 triples, read whole.
- orgs: 6 organizations (type, label, size); one size value is a string: 18 triples, read whole.
- events: 150 events (type, date, organizer): 450 triples, beyond the profile's row bound, so sampled.
- archive: declared by the metadata but empty.
- private: holds data but is not authorized; it must never be probed.

The metadata (VoID, Service Description, SHACL, OWL/RDFS) is mostly correct, with planted discrepancies:
a stale triple count, a property partition with no data, a wrong entity count, an empty declared graph and
an rdfs:range that one value breaks. It also names one undocumented predicate by omission (internalNote).
"""

from rdflib import Dataset, Literal, RDF, URIRef, XSD

from ariadne.ir import GraphScope, SourceView

VIEW = SourceView(source="synthetic-standards", view="authorized")
G = {name: f"urn:g:{name}" for name in ("people", "orgs", "events", "archive", "private")}
AUTHORIZED = GraphScope(mode="named_set", graphs=tuple(sorted(G[n] for n in ("people", "orgs", "events", "archive"))))
EX = "urn:ex:"
ex = lambda name: URIRef(EX + name)
ATTRIBUTION = "synthetic provider metadata, supplied by the operator for this test"


def dataset(*, orgs_size_fixed=False):
    data = Dataset()
    people, orgs, events, private = (data.graph(URIRef(G[n])) for n in ("people", "orgs", "events", "private"))
    for i in range(6):
        org = URIRef(f"urn:org:{i}")
        orgs.add((org, RDF.type, ex("Organization")))
        orgs.add((org, ex("label"), Literal(f"Organization {i}")))
        large = i == 5 and not orgs_size_fixed
        orgs.add((org, ex("size"), Literal("large") if large else Literal(10 * (i + 1), datatype=XSD.integer)))
    for i in range(30):
        person = URIRef(f"urn:person:{i}")
        people.add((person, RDF.type, ex("Person")))
        people.add((person, ex("name"), Literal(f"Person {i}")))
        people.add((person, ex("age"), Literal(20 + i, datatype=XSD.integer)))
        people.add((person, ex("worksFor"), URIRef(f"urn:org:{i % 6}")))
    for i in range(3):
        people.add((URIRef(f"urn:person:{i}"), ex("internalNote"), Literal(f"note {i}")))
    for i in range(150):
        event = URIRef(f"urn:event:{i}")
        events.add((event, RDF.type, ex("Event")))
        events.add((event, ex("date"), Literal(f"2026-01-{1 + i % 28:02d}", datatype=XSD.date)))
        events.add((event, ex("organizer"), URIRef(f"urn:org:{i % 6}")))
    for i in range(5):
        private.add((URIRef(f"urn:secret:{i}"), ex("secret"), Literal(i)))
    return data


PREFIXES = """@prefix sd: <http://www.w3.org/ns/sparql-service-description#> .
@prefix void: <http://rdfs.org/ns/void#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <urn:ex:> .
"""

SERVICE = """<urn:meta:service> a sd:Service ; sd:defaultDataset [ a sd:Dataset ;
    sd:namedGraph [ sd:name <urn:g:people> ; sd:graph <urn:meta:people> ] ,
                  [ sd:name <urn:g:orgs> ; sd:graph <urn:meta:orgs> ] ,
                  [ sd:name <urn:g:events> ; sd:graph <urn:meta:events> ] ,
                  [ sd:name <urn:g:archive> ] ,
                  [ sd:name <urn:g:private> ] ] .
"""

RICH = PREFIXES + SERVICE + """
<urn:meta:people> a void:Dataset ; void:triples 123 ;
    void:classPartition [ void:class ex:Person ; void:entities 30 ] ;
    void:propertyPartition [ void:property ex:name ; void:triples 30 ] ,
                           [ void:property ex:age ; void:triples 30 ] ,
                           [ void:property ex:worksFor ; void:triples 30 ] .
<urn:meta:orgs> a void:Dataset ; void:triples 20 ;
    void:classPartition [ void:class ex:Organization ; void:entities 7 ] ;
    void:propertyPartition [ void:property ex:label ; void:triples 6 ] ,
                           [ void:property ex:formerCode ; void:triples 6 ] .
<urn:meta:events> a void:Dataset ; void:triples 450 ; void:uriSpace "urn:event:" ;
    void:classPartition [ void:class ex:Event ; void:entities 150 ] .
<urn:meta:link> a void:Linkset ; void:linkPredicate ex:worksFor ;
    void:subjectsTarget <urn:meta:people> ; void:objectsTarget <urn:meta:orgs> .

ex:Person a owl:Class . ex:Organization a owl:Class . ex:Reviewer a owl:Class .
ex:age a owl:DatatypeProperty ; rdfs:range xsd:integer ; rdfs:domain ex:Person .
ex:size a owl:DatatypeProperty ; rdfs:range xsd:integer .

ex:PersonShape a sh:NodeShape ; sh:targetClass ex:Person ;
    sh:property [ sh:path ex:name ; sh:datatype xsd:string ; sh:minCount 1 ] ,
                [ sh:path ex:worksFor ; sh:nodeKind sh:IRI ] .
ex:EventShape a sh:NodeShape ; sh:targetClass ex:Event ;
    sh:property [ sh:path ex:date ; sh:datatype xsd:date ] .
ex:ReviewShape a sh:NodeShape ; sh:targetClass ex:Reviewer .
"""

PARTIAL = PREFIXES + SERVICE  # Graph names only.

# (vocabulary, claim, graph or None, term or None, value or None) -> expected verdict, by construction.
P, O, E = G["people"], G["orgs"], G["events"]
EXPECTED = {
    ("sd", "graph_present", P, None, None): "supported",
    ("sd", "graph_present", O, None, None): "supported",
    ("sd", "graph_present", E, None, None): "supported",
    ("sd", "graph_present", G["archive"], None, None): "unestablished",  # planted: declared graph is empty (valid in SD)
    ("sd", "graph_present", G["private"], None, None): "not_checkable",  # outside authorization, never probed
    ("void", "triple_count", P, None, "123"): "supported",
    ("void", "class_present", P, EX + "Person", None): "supported",
    ("void", "class_count", P, EX + "Person", "30"): "supported",
    ("void", "predicate_present", P, EX + "name", None): "supported",
    ("void", "predicate_count", P, EX + "name", "30"): "supported",
    ("void", "predicate_present", P, EX + "age", None): "supported",
    ("void", "predicate_count", P, EX + "age", "30"): "supported",
    ("void", "predicate_present", P, EX + "worksFor", None): "supported",
    ("void", "predicate_count", P, EX + "worksFor", "30"): "supported",
    ("void", "triple_count", O, None, "20"): "contradicted",  # planted: stale count (18)
    ("void", "class_present", O, EX + "Organization", None): "supported",
    ("void", "class_count", O, EX + "Organization", "7"): "contradicted",  # planted: wrong count (6)
    ("void", "predicate_present", O, EX + "label", None): "supported",
    ("void", "predicate_count", O, EX + "label", "6"): "supported",
    ("void", "predicate_present", O, EX + "formerCode", None): "contradicted",  # planted: partition with no data
    ("void", "predicate_count", O, EX + "formerCode", "6"): "contradicted",
    ("void", "triple_count", E, None, "450"): "unestablished",  # sampled graph: no exhaustive count
    ("void", "class_present", E, EX + "Event", None): "supported",
    ("void", "class_count", E, EX + "Event", "150"): "unestablished",
    ("void", "deferred", E, None, "urn:event:"): "not_checkable",
    ("void", "deferred", None, EX + "worksFor", None): "not_checkable",
    ("rdfs-owl", "class_present", None, EX + "Person", None): "supported",
    ("rdfs-owl", "class_present", None, EX + "Organization", None): "supported",
    ("rdfs-owl", "class_present", None, EX + "Reviewer", None): "unestablished",  # declared, no instances
    ("rdfs-owl", "predicate_present", None, EX + "age", None): "supported",
    ("rdfs-owl", "object_form", None, EX + "age", "datatype " + str(XSD.integer)): "supported",
    ("rdfs-owl", "deferred", None, EX + "age", EX + "Person"): "not_checkable",
    ("rdfs-owl", "predicate_present", None, EX + "size", None): "supported",
    ("rdfs-owl", "object_form", None, EX + "size", "datatype " + str(XSD.integer)): "divergent",  # planted: a range, not a constraint
    ("shacl", "class_present", None, EX + "Person", None): "supported",
    ("shacl", "predicate_present", None, EX + "name", None): "supported",
    ("shacl", "object_form", None, EX + "name", "datatype " + str(XSD.string)): "supported",
    ("shacl", "deferred", None, EX + "name", "1"): "not_checkable",
    ("shacl", "predicate_present", None, EX + "worksFor", None): "supported",
    ("shacl", "object_form", None, EX + "worksFor", "kind iri"): "supported",
    ("shacl", "class_present", None, EX + "Event", None): "supported",
    ("shacl", "predicate_present", None, EX + "date", None): "supported",
    ("shacl", "object_form", None, EX + "date", "datatype " + str(XSD.date)): "unestablished",  # sampled graph
    ("shacl", "class_present", None, EX + "Reviewer", None): "unestablished",
}


def key(claim):
    return (claim.vocabulary, claim.claim, claim.graphs[0] if claim.graphs else None, claim.term, claim.value)
