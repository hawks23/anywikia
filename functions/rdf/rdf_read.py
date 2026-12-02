"""Read keyboard facts and their statement details for review."""

import re
from rdflib import Graph, RDFS, SKOS, URIRef
from rdflib.compare import to_isomorphic
from functions.qlever.qlever_runtime import decode_term
from functions.rdf.rdf_models import BASE, KB, PROV, WB, entity_uri, property_catalog


def display_name(graph, subject):
    """Prefer an English label, then another label, then the entity ID."""
    labels = sorted(
        graph.objects(subject, RDFS.label), key=lambda v: (v.language != "en", str(v))
    )
    return str(labels[0]) if labels else str(subject).removeprefix(str(KB))


def statement_version(graph, statement):
    """Fingerprint a statement and its quantity/reference data for safe replacement."""
    relevant = Graph()
    for triple in graph.triples((statement, None, None)):
        relevant.add(triple)
        # Follow only metadata links, not entity values with unrelated properties.
        if (
            str(triple[1]).startswith(BASE + "prop/statement/value/")
            or triple[1] == PROV.wasDerivedFrom
        ):
            for detail in graph.triples((triple[2], None, None)):
                relevant.add(detail)
    return str(to_isomorphic(relevant).graph_digest())


def property_uri(kind, pid):
    """Build a trusted property URI, for example direct/P2 or statement/P2."""
    return URIRef(BASE + "prop/" + kind + pid)


def review_row(graph, subject, spec, value):
    """Describe a direct value. Full statements also supply editing details."""
    label = None
    local_id = None
    if isinstance(value, URIRef):
        label = display_name(graph, value)
        if str(value).startswith(str(KB)):
            local_id = str(value).removeprefix(str(KB))
    return {
        "subject": str(subject),
        "property_id": spec["property_id"],
        "label": spec["label"],
        "value": str(value),
        "value_label": label,
        "value_id": local_id,
        "statement": None,
        "version": None,
        "unit_uri": None,
        "replaceable": False,
    }


def read_statement_records(graph, target):
    """Read an in-memory graph into review rows, including prices on linked offers.

    This performs no network request. Each row describes a stored value and,
    when available, its statement identity, version and safe-replacement flag.

    Used to read the properties of a specific entity
    """
    rows = []
    for spec in property_catalog():
        pid = spec["property_id"]
        subjects = {target}
        if pid == "P25":
            subjects.update(graph.subjects(property_uri("direct/", "P24"), target))
        for subject in subjects:
            described = set()
            for statement in graph.objects(subject, property_uri("", pid)):
                values = list(graph.objects(statement, property_uri("statement/", pid)))
                for value in values:
                    nodes = list(
                        graph.objects(statement, property_uri("statement/value/", pid))
                    )
                    units = (
                        list(graph.objects(nodes[0], WB.quantityUnit))
                        if len(nodes) == 1
                        else []
                    )
                    unit = units[0] if len(units) == 1 else None
                    quantity_ok = spec["value_type"] != "Quantity" or (
                        len(nodes) == 1
                        and len(units) == 1
                        and set(graph.objects(nodes[0], WB.quantityAmount)) == {value}
                    )
                    qualifiers = any(
                        str(p).startswith(BASE + "prop/qualifier/")
                        for p in graph.predicates(statement)
                    )
                    ranks = set(graph.objects(statement, WB.rank))
                    row = review_row(graph, subject, spec, value)
                    row["statement"] = str(statement)
                    row["version"] = statement_version(graph, statement)
                    row["unit_uri"] = str(unit) if unit else None
                    row["replaceable"] = (
                        not qualifiers and ranks == {WB.NormalRank}
                        and len(values) == 1 and quantity_ok
                    )
                    rows.append(row)
                    described.add(str(value))
            for value in graph.objects(subject, property_uri("direct/", pid)):
                if str(value) not in described:
                    rows.append(review_row(graph, subject, spec, value))
    return rows


def inspect_entity(runtime, qid):
    """Read only this entity, linked offers and their statement metadata.

    Inspection is display data, not a save authorization. Saving independently
    validates the current graph and the selected statement version.
    """
    target = entity_uri(qid)
    properties = property_catalog()
    claims = "|".join(property_uri("", p["property_id"]).n3() for p in properties)
    details = "|".join(
        [property_uri("statement/value/", p["property_id"]).n3() for p in properties]
        + [PROV.wasDerivedFrom.n3()]
    )
    # Bounded paths: keyboard/offer -> statement -> quantity/reference.
    # Include every predicate on each node so qualifiers, ranks and malformed
    # quantities still prevent unsafe replacement just as in a full snapshot.
    query = f"""
SELECT DISTINCT ?s ?p ?o WHERE {{
  {target.n3()} (^{property_uri("direct/", "P24").n3()})? ?root .
  ?root ({claims})? ?node .
  {{ ?node ({details})? ?s . ?s ?p ?o . }}
  UNION {{ ?node ?valuePredicate ?s . ?s <{RDFS.label}> ?o . BIND(<{RDFS.label}> AS ?p) }}
}} LIMIT 100001
"""
    rows = runtime.query(query)["results"]["bindings"]
    if len(rows) > 100000:
        raise ValueError("Entity inspection exceeds 100,000 related triples.")
    graph = Graph()
    for row in rows:
        graph.add(tuple(decode_term(row[key]) for key in ("s", "p", "o")))
    if not any(graph.triples((target, None, None))):
        raise ValueError("No such entity in the working graph.")
    return {
        "id": qid,
        "name": display_name(graph, target),
        "statements": read_statement_records(graph, target),
    }

def search_entities(runtime, text):
    """Return local entity candidates matching a name, alias or QID.
    When we want to do operations on local RDf and want to fetch data regarding that name/alias"""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 250:
        raise ValueError("Enter a name or local QID to search.")
    needle = text.strip().casefold()
    graph = runtime.snapshot()
    found = {}
    for p in (RDFS.label, SKOS.altLabel):
        for subject, label in graph.subject_objects(p):
            qid = str(subject).removeprefix(str(KB))
            if re.fullmatch(r"Q[1-9][0-9]*", qid) and (
                needle in str(label).casefold() or needle == qid.casefold()
            ):
                found[qid] = {
                    "id": qid,
                    "name": str(graph.value(subject, RDFS.label) or label),
                }
    return sorted(
        found.values(), key=lambda r: (r["name"].casefold() != needle, r["name"])
    )[:30]
