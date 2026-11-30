"""Validate reviewed edits, build RDF, apply one SPARQL update, and read it back.

A small operation journal allows the same save request to be retried safely.
It is written only after the user confirms saving; there is no preview lifecycle.
"""

import json
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from rdflib import BNode, Graph, Literal, RDF, RDFS, SKOS, URIRef, XSD
from rdflib.compare import to_isomorphic

from functions.qlever_runtime import atomic_json, decode_term
from functions.api_models import ChangeRequest
from functions.rdf_models import (
    APP,
    BASE,
    KB,
    PROV,
    WB,
    entity_uri,
    property_catalog,
    value_terms,
)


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


def predicate(kind, pid):
    """Build a trusted property URI, for example direct/P2 or statement/P2."""
    return URIRef(BASE + "prop/" + kind + pid)


def revision(graph):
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


def triples_text(triples):
    """Serialize update triples as N-Triples; reject blank nodes we cannot address safely."""
    if any(isinstance(term, BNode) for triple in triples for term in triple):
        raise ValueError("Editing statements with blank-node terms is not supported.")
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    return graph.serialize(format="nt")


def records(graph, target):
    """Full statement identities, including prices on linked offers."""
    rows = []
    for spec in property_catalog():
        pid = spec["property_id"]
        subjects = {target}
        if pid == "P25":
            subjects.update(graph.subjects(predicate("direct/", "P24"), target))
        for subject in subjects:
            for statement in graph.objects(subject, predicate("", pid)):
                values = list(graph.objects(statement, predicate("statement/", pid)))
                for value in values:
                    nodes = list(
                        graph.objects(statement, predicate("statement/value/", pid))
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
                    rows.append(
                        {
                            "statement": str(statement),
                            "version": statement_version(graph, statement),
                            "subject": str(subject),
                            "property_id": pid,
                            "label": spec["label"],
                            "value": str(value),
                            "value_label": (
                                display_name(graph, value)
                                if isinstance(value, URIRef)
                                else None
                            ),
                            "unit_uri": str(unit) if unit else None,
                            "value_id": (
                                str(value).removeprefix(str(KB))
                                if isinstance(value, URIRef)
                                and str(value).startswith(str(KB))
                                else None
                            ),
                            "replaceable": not qualifiers
                            and ranks == {WB.NormalRank}
                            and len(values) == 1
                            and quantity_ok,
                        }
                    )
            # Some imported data has only a direct triple. Show it for comparison,
            # but do not invent a statement identity or offer unsafe replacement.
            described = {
                r["value"]
                for r in rows
                if r["subject"] == str(subject) and r["property_id"] == pid
            }
            for value in graph.objects(subject, predicate("direct/", pid)):
                if str(value) not in described:
                    rows.append(
                        {
                            "statement": None,
                            "version": None,
                            "subject": str(subject),
                            "property_id": pid,
                            "label": spec["label"],
                            "value": str(value),
                            "value_label": (
                                display_name(graph, value)
                                if isinstance(value, URIRef)
                                else None
                            ),
                            "value_id": (
                                str(value).removeprefix(str(KB))
                                if isinstance(value, URIRef)
                                and str(value).startswith(str(KB))
                                else None
                            ),
                            "unit_uri": None,
                            "replaceable": False,
                        }
                    )
    return rows


def same_value(stored, value):
    """Compare numbers by decimal value and other terms by their stored text."""
    if isinstance(value, Literal) and value.datatype == XSD.decimal:
        try:
            return Decimal(stored) == Decimal(str(value))
        except InvalidOperation:
            return False
    return stored == str(value)


def next_ids(graph):
    """Allocate unused local numeric QIDs above those already present in the graph."""
    highest = max(
        (
            int(str(s)[len(str(KB)) + 1 :])
            for s in graph.all_nodes()
            if re.fullmatch(re.escape(str(KB)) + r"Q[1-9][0-9]*", str(s))
        ),
        default=0,
    )
    while True:
        highest += 1
        yield KB["Q" + str(highest)]


def add_statement(
    graph, subject, pid, value, unit, evidence, operation, source, manual
):
    """Attach direct and full statement triples, quantity metadata and review evidence."""
    statement = URIRef(
        BASE + "entity/statement/" + subject.split("/")[-1] + "-" + uuid.uuid4().hex
    )
    graph.add((subject, predicate("", pid), statement))
    graph.add((subject, predicate("direct/", pid), value))
    graph.add((statement, predicate("statement/", pid), value))
    graph.add((statement, WB.rank, WB.NormalRank))
    graph.add((statement, RDF.type, WB.BestRank))
    graph.add((statement, APP.operation, operation))
    reference = URIRef("urn:anywikia:reference:" + uuid.uuid4().hex)
    graph.add((statement, PROV.wasDerivedFrom, reference))
    graph.add((reference, APP.sourceText, Literal(source)))
    graph.add((reference, APP.evidence, Literal(evidence)))
    graph.add(
        (
            reference,
            APP.entryKind,
            Literal("manual" if manual else "reviewed extraction"),
        )
    )
    if unit is not None:
        node = URIRef(BASE + "value/" + uuid.uuid4().hex)
        graph.add((statement, predicate("statement/value/", pid), node))
        graph.add((node, RDF.type, WB.QuantityValue))
        graph.add((node, WB.quantityAmount, value))
        graph.add((node, WB.quantityUnit, unit))
    return statement


def build_change(graph, request, operation_id):
    """Build a new graph and human-readable plan without modifying the input."""
    if not request.confirmed:
        raise ValueError(
            "Confirm the matched entity or confirm creation before saving changes."
        )
    name = request.name.strip()
    if not name:
        raise ValueError("Entity name cannot be blank.")
    updated = Graph()
    for triple in graph:
        updated.add(triple)
    identifiers = next_ids(graph)
    new = request.mode == "new"
    if new:
        if request.target_id:
            raise ValueError("A new entity must not have an existing target ID.")
        names = {name.casefold(), *(a.strip().casefold() for a in request.aliases)}
        if "" in names:
            raise ValueError("Aliases cannot be blank.")
        for p in (RDFS.label, SKOS.altLabel):
            for s, label in graph.subject_objects(p):
                if (
                    str(s).startswith(str(KB) + "Q")
                    and str(label).strip().casefold() in names
                ):
                    raise ValueError(
                        f"A matching name or alias already exists: {s}. Review that entity first."
                    )
        target = next(identifiers)
        updated.add((target, RDFS.label, Literal(name, lang="en")))
        updated.add((target, RDF.type, APP.Keyboard))
        for alias in request.aliases:
            if len(alias) > 250:
                raise ValueError("Alias is too long.")
            updated.add((target, SKOS.altLabel, Literal(alias.strip(), lang="en")))
    else:
        target = entity_uri(request.target_id)
        if not any(graph.triples((target, RDFS.label, None))):
            raise ValueError(
                "The confirmed entity does not exist in the working graph."
            )
        if not any(str(label) == name for label in graph.objects(target, RDFS.label)):
            raise ValueError(
                "The reviewed name changed after matching. Confirm the entity again."
            )
    operation = URIRef("urn:anywikia:operation:" + operation_id)
    available = {r["statement"]: r for r in records(graph, target)}
    replaced = set()
    summary = []
    created_values = {}
    for claim in request.claims:
        pid = claim.property_id
        if claim.create_value_entity:
            spec = next(
                (p for p in property_catalog() if p["property_id"] == pid), None
            )
            if not spec or spec["value_type"] != "WikibaseItem":
                raise ValueError(
                    "Only entity-valued properties can create a value entity."
                )
            label = claim.value.strip()
            if (
                not claim.value_confirmed
                or claim.value_id
                or not 1 <= len(label) <= 250
            ):
                raise ValueError(
                    f"{spec['label']}: explicitly confirm a new value entity with a name (1–250 characters)."
                )
            key = label.casefold()
            if key not in created_values:
                for pred in (RDFS.label, SKOS.altLabel):
                    for subject_, existing in updated.subject_objects(pred):
                        if (
                            str(subject_).startswith(str(KB) + "Q")
                            and str(existing).strip().casefold() == key
                        ):
                            raise ValueError(
                                f"{spec['label']}: '{label}' already has a local entity ({subject_}). Search and confirm it instead."
                            )
                value_entity = next(identifiers)
                created_values[key] = value_entity
                updated.add((value_entity, RDFS.label, Literal(label, lang="en")))
                updated.add((value_entity, RDF.type, APP.ValueEntity))
                updated.add((value_entity, APP.operation, operation))
                summary.append(
                    {
                        "property": pid,
                        "action": "create value entity",
                        "value": label,
                        "unit": None,
                        "subject": str(value_entity).removeprefix(str(KB)),
                    }
                )
            claim = claim.model_copy(
                update={"value_id": str(created_values[key]).removeprefix(str(KB))}
            )
        value, unit = value_terms(claim, updated)
        subject = target
        if claim.action == "replace":
            row = available.get(claim.statement)
            if new or not row or row["property_id"] != pid or not row["replaceable"]:
                raise ValueError(
                    "Choose an editable stored statement of this property to replace. Qualified or specially ranked statements require separate handling."
                )
            if claim.expected_version != row["version"]:
                raise ValueError(
                    "This stored statement changed or its version is missing. Refresh it before replacing."
                )
            if claim.statement in replaced:
                raise ValueError(
                    "The same stored statement cannot be replaced twice in one save."
                )
            replaced.add(claim.statement)
            subject = URIRef(row["subject"])
        # Don't corrupt truthy direct triples when preferred/deprecated ranks exist.
        for statement in graph.objects(subject, predicate("", pid)):
            if set(graph.objects(statement, WB.rank)) != {WB.NormalRank}:
                raise ValueError(
                    "This property has non-normal ranks; automatic changes are not supported."
                )
        current = records(updated, target)
        duplicate = next(
            (
                r
                for r in current
                if r["statement"]
                and r["property_id"] == pid
                and same_value(r["value"], value)
                and r["unit_uri"] == (str(unit) if unit else None)
                and (
                    pid != "P25"
                    or any(
                        str(e) == claim.evidence
                        for ref in updated.objects(
                            URIRef(r["statement"]), PROV.wasDerivedFrom
                        )
                        for e in updated.objects(ref, APP.evidence)
                    )
                )
            ),
            None,
        )
        if claim.action == "add" and duplicate:
            summary.append(
                {
                    "property": pid,
                    "action": "already exists",
                    "value": str(value),
                    "unit": claim.unit,
                }
            )
            continue
        if claim.action == "replace":
            statement = URIRef(claim.statement)
            old_value = graph.value(statement, predicate("statement/", pid))
            updated.remove((subject, predicate("", pid), statement))
            updated.remove((statement, None, None))
            # Leave shared value/reference nodes intact. Other statements may use them.
            other_values = {
                v
                for st in updated.objects(subject, predicate("", pid))
                for v in updated.objects(st, predicate("statement/", pid))
            }
            if old_value not in other_values:
                updated.remove((subject, predicate("direct/", pid), old_value))
        elif pid == "P25":
            subject = next(identifiers)
            updated.add((subject, RDF.type, APP.Offer))
            updated.add(
                (subject, RDFS.label, Literal("Reviewed offer for " + name, lang="en"))
            )
            add_statement(
                updated,
                subject,
                "P24",
                target,
                None,
                claim.evidence,
                operation,
                request.source,
                claim.manual,
            )
        add_statement(
            updated,
            subject,
            pid,
            value,
            unit,
            claim.evidence,
            operation,
            request.source,
            claim.manual,
        )
        summary.append(
            {
                "property": pid,
                "action": claim.action,
                "value": str(value),
                "unit": claim.unit,
                "subject": str(subject).split("/")[-1],
                "replaces": claim.statement,
            }
        )
    updated.add((operation, RDF.type, APP.ConfirmedChange))
    updated.add((operation, APP.target, target))
    updated.add(
        (
            operation,
            PROV.generatedAtTime,
            Literal(datetime.now(timezone.utc).isoformat(), datatype=XSD.dateTime),
        )
    )
    return updated, str(target).split("/")[-1], summary


class RDFStore:
    """Read entities and coordinate confirmed, idempotent writes against one runtime."""

    def __init__(self, runtime):
        self.runtime = runtime

    def inspect(self, qid):
        """Read only this entity, linked offers and their statement metadata.

        Inspection is display data, not a save authorization. Saving independently
        validates the current graph and the selected statement version.
        """
        target = entity_uri(qid)
        properties = property_catalog()
        claims = "|".join(predicate("", p["property_id"]).n3() for p in properties)
        details = "|".join(
            [predicate("statement/value/", p["property_id"]).n3() for p in properties]
            + [PROV.wasDerivedFrom.n3()]
        )
        # Bounded paths: keyboard/offer -> statement -> quantity/reference.
        # Include every predicate on each node so qualifiers, ranks and malformed
        # quantities still prevent unsafe replacement just as in a full snapshot.
        query = f"""
SELECT DISTINCT ?s ?p ?o WHERE {{
  {target.n3()} (^{predicate("direct/", "P24").n3()})? ?root .
  ?root ({claims})? ?node .
  {{ ?node ({details})? ?s . ?s ?p ?o . }}
  UNION {{ ?node ?valuePredicate ?s . ?s <{RDFS.label}> ?o . BIND(<{RDFS.label}> AS ?p) }}
}} LIMIT 100001
"""
        rows = self.runtime.query(query)["results"]["bindings"]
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
            "statements": records(graph, target),
        }

    def search(self, text):
        """Return local entity candidates matching a name, alias or QID."""
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 250:
            raise ValueError("Enter a name or local QID to search.")
        needle = text.strip().casefold()
        graph = self.runtime.snapshot()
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

    def save(self, payload):
        """Validate, apply and verify a confirmed request under the graph write lock.

        Persist the exact RDF additions/deletions before sending them. On a retry,
        the request ID identifies that same operation, even after a server restart.
        A graph revision is used only to prevent an uncertain retry against changed
        data. Ordinary replacements use the selected statement's version instead.
        """
        request = ChangeRequest.model_validate(payload)
        if request.confirmed is not True:
            raise ValueError("Confirm the changes before saving.")
        operation_id = request.request_id
        operation = URIRef("urn:anywikia:operation:" + operation_id)
        path = self.runtime.root / "operations" / (operation_id + ".json")
        with self.runtime.exclusive():
            self.runtime.assert_ready()
            graph = self.runtime.snapshot()
            if path.exists():
                record = json.loads(path.read_text(encoding="utf-8"))
                if record["request"] != request.model_dump():
                    raise ValueError(
                        "This request ID belongs to different changes. Retry the original request."
                    )
            else:
                changed, qid, summary = build_change(graph, request, operation_id)
                record = {
                    "request": request.model_dump(),
                    "target": qid,
                    "revision": revision(graph),
                    "summary": summary,
                    "additions": triples_text(set(changed) - set(graph)),
                    "deletions": triples_text(set(graph) - set(changed)),
                }
                atomic_json(path, record)
            additions = set(Graph().parse(data=record["additions"], format="nt"))
            deletions = set(Graph().parse(data=record["deletions"], format="nt"))
            if (operation, RDF.type, APP.ConfirmedChange) in graph:
                return {
                    "status": "already_applied",
                    "entity_id": record["target"],
                    "operation_id": operation_id,
                    "summary": record["summary"],
                    **verification_report(additions, deletions, graph),
                }
            if revision(graph) != record["revision"]:
                raise ValueError(
                    "The graph changed during an uncertain save. Inspect it before starting a new request."
                )
            # Values are serialized by RDFLib, never interpolated from raw browser text.
            query = f"DELETE {{ {record['deletions']} }} INSERT {{ {record['additions']} }} WHERE {{ }}"
            try:
                self.runtime.update(query)
            except Exception:
                # A lost response does not prove failure: check the operation marker.
                pass
            try:
                after = self.runtime.snapshot()
            except Exception as error:
                raise RuntimeError(
                    "Cannot verify the save. Retry the same request ID and body."
                ) from error
            if (operation, RDF.type, APP.ConfirmedChange) not in after:
                raise RuntimeError(
                    "Update status uncertain. Retry the same request ID and body."
                )
            report = verification_report(additions, deletions, after)
            return {
                "status": "updated" if report["verified"] else "applied_unverified",
                "entity_id": record["target"],
                "operation_id": operation_id,
                "summary": record["summary"],
                **report,
            }
