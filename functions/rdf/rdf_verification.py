"""Compare saved RDF facts with the exact changes requested by the user."""

from decimal import Decimal
from rdflib import BNode, Graph, Literal, RDF, URIRef, XSD
from rdflib.compare import to_isomorphic
from functions.rdf.rdf_models import APP


def graph_version(graph):
    """Fingerprint the graph to detect changes before retrying an uncertain save."""
    return str(to_isomorphic(graph).graph_digest())


def verification_triples(triples):
    """QLever may return decimal 90 as 90.0; compare numeric value on read-back."""

    def term_key(term):
        if isinstance(term, Literal) and term.datatype == XSD.decimal:
            return ("decimal", Decimal(str(term)))
        if (
            isinstance(term, Literal)
            and not term.language
            and term.datatype in (None, XSD.string)
        ):
            return ("string", str(term))
        return term

    return {tuple(term_key(term) for term in triple) for triple in triples}


def verification_report(additions, deletions, graph):
    """Compare expected deltas to read-back and summarize any mismatch."""
    expected, removed, actual = map(verification_triples, (additions, deletions, graph))
    missing = expected - actual
    remaining = (removed - expected) & actual
    return {
        "verified": not missing and not remaining,
        "missing_triples": len(missing),
        "remaining_deleted_triples": len(remaining),
        "mismatched_predicates": sorted({str(t[1]) for t in missing | remaining}),
    }


def serialize_update_triples(triples):
    """Serialize update triples as N-Triples; reject blank nodes we cannot address safely."""
    if any(isinstance(term, BNode) for triple in triples for term in triple):
        raise ValueError("Editing statements with blank-node terms is not supported.")
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    return graph.serialize(format="nt")


def operation_was_applied(graph, request_id):
    """Check the marker written in the same SPARQL update as the requested changes."""
    marker = URIRef("urn:anywikia:operation:" + request_id)
    return (marker, RDF.type, APP.ConfirmedChange) in graph


def describe_save_result(graph, operation, already_applied=False):
    """Compare journaled changes with the graph and build the HTTP response data."""
    additions = set(Graph().parse(data=operation["additions"], format="nt"))
    deletions = set(Graph().parse(data=operation["deletions"], format="nt"))
    report = verification_report(additions, deletions, graph)
    status = "updated" if report["verified"] else "applied_unverified"
    if already_applied:
        status = "already_applied"
    return {
        "status": status,
        "entity_id": operation["target"],
        "operation_id": operation["request"]["request_id"],
        "summary": operation["summary"],
        **report,
    }
