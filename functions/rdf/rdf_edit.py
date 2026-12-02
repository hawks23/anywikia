"""Build a proposed keyboard graph in memory, including units and evidence."""

import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from rdflib import Graph, Literal, RDF, RDFS, SKOS, URIRef, XSD
from functions.rdf.rdf_models import APP, BASE, KB, PROV, WB, entity_uri, property_catalog, validate_claim_value
from functions.rdf.rdf_read import property_uri, read_statement_records


def same_value(stored, value):
    """Compare numbers by decimal value and other terms by their stored text."""
    if isinstance(value, Literal) and value.datatype == XSD.decimal:
        try:
            return Decimal(stored) == Decimal(str(value))
        except InvalidOperation:
            return False
    return stored == str(value)


def allocate_entity_ids(graph):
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


def add_statement_to_graph(
    graph, subject, pid, value, unit, evidence, operation, source, manual
):
    """Add direct/statement triples, quantity data and evidence to an in-memory graph."""
    statement = URIRef(
        BASE + "entity/statement/" + subject.split("/")[-1] + "-" + uuid.uuid4().hex
    )
    graph.add((subject, property_uri("", pid), statement))
    graph.add((subject, property_uri("direct/", pid), value))
    graph.add((statement, property_uri("statement/", pid), value))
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
        graph.add((statement, property_uri("statement/value/", pid), node))
        graph.add((node, RDF.type, WB.QuantityValue))
        graph.add((node, WB.quantityAmount, value))
        graph.add((node, WB.quantityUnit, unit))
    return statement


def build_reviewed_graph(graph, request, operation_id):
    """Build a proposed graph and summary without changing the live database.

    Read top to bottom: copy, choose keyboard, process claims, mark operation.
    All graph.add/remove calls below affect only the in-memory copy. save()
    sends the final difference to QLever after every claim has passed validation.
    """
    if not request.confirmed:
        raise ValueError(
            "Confirm the matched entity or confirm creation before saving changes."
        )
    if not request.name.strip():
        raise ValueError("Entity name cannot be blank.")

    # 1. Work on a copy so a rejected claim cannot partially change live RDF.
    updated = Graph()
    for triple in graph:
        updated.add(triple)
    identifiers = allocate_entity_ids(graph)
    target = select_or_create_keyboard(graph, updated, request, identifiers)
    operation = URIRef("urn:anywikia:operation:" + operation_id)
    available = {row["statement"]: row for row in read_statement_records(graph, target)}
    replaced = set()
    created_values = {}
    summary = []

    # 2. Validate and apply each selected claim to the proposed graph only.
    for claim in request.claims:
        if claim.create_value_entity:
            claim = create_claim_value_entity(
                updated, claim, identifiers, operation, created_values, summary
            )
        value, unit = validate_claim_value(claim, updated)
        pid = claim.property_id
        subject = target
        if claim.action == "replace":
            subject = validate_replacement(
                claim, available, replaced, request.mode == "new"
            )
        # Direct values must not conflict with preferred/deprecated rank rules.
        for statement in graph.objects(subject, property_uri("", pid)):
            if set(graph.objects(statement, WB.rank)) != {WB.NormalRank}:
                raise ValueError(
                    "This property has non-normal ranks; automatic changes are not supported."
                )

        duplicate = find_duplicate_claim(updated, target, claim, value, unit)
        if claim.action == "add" and duplicate:
            summary.append({
                "property": pid, "action": "already exists",
                "value": str(value), "unit": claim.unit,
            })
            continue

        if claim.action == "replace":
            remove_replaced_statement(graph, updated, subject, claim)
        elif pid == "P25":
            subject = create_price_offer(
                updated, target, claim, request, operation, identifiers
            )
        add_statement_to_graph(
            updated, subject, pid, value, unit,
            claim.evidence, operation, request.source, claim.manual,
        )
        summary.append({
            "property": pid, "action": claim.action, "value": str(value),
            "unit": claim.unit, "subject": str(subject).split("/")[-1],
            "replaces": claim.statement,
        })

    # 3. Include the retry marker in the same graph change as the statements.
    add_operation_marker(updated, target, operation)
    return updated, str(target).split("/")[-1], summary


def select_or_create_keyboard(graph, updated, request, identifiers):
    """Return the confirmed target URI; create new keyboard triples only in updated."""
    name = request.name.strip()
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
    return target


def create_claim_value_entity(
    updated, claim, identifiers, operation, created_values, summary
):
    """Create a confirmed manufacturer/color/etc. in memory and return its claim.

    Reuse a value entity created earlier in this save. The request itself stays
    unchanged: model_copy attaches the allocated ID to a separate claim object.
    """
    pid = claim.property_id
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
            f"{spec['label']}: explicitly confirm a new value entity with a name (1â€“250 characters)."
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
    return claim


def validate_replacement(claim, available, replaced, is_new):
    """Check ownership, property, editability and version; return the statement owner."""
    pid = claim.property_id
    row = available.get(claim.statement)
    if is_new or not row or row["property_id"] != pid or not row["replaceable"]:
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
    return subject


def find_duplicate_claim(graph, target, claim, value, unit):
    """Find an equivalent full statement; prices also need matching offer evidence."""
    for row in read_statement_records(graph, target):
        if not row["statement"] or row["property_id"] != claim.property_id:
            continue
        if not same_value(row["value"], value):
            continue
        if row["unit_uri"] != (str(unit) if unit else None):
            continue
        if claim.property_id == "P25":
            statement = URIRef(row["statement"])
            evidence_matches = any(
                str(evidence) == claim.evidence
                for reference in graph.objects(statement, PROV.wasDerivedFrom)
                for evidence in graph.objects(reference, APP.evidence)
            )
            if not evidence_matches:
                continue
        return row
    return None


def remove_replaced_statement(graph, updated, subject, claim):
    """Remove only the selected statement from updated; preserve shared metadata."""
    pid = claim.property_id
    statement = URIRef(claim.statement)
    old_value = graph.value(statement, property_uri("statement/", pid))
    updated.remove((subject, property_uri("", pid), statement))
    updated.remove((statement, None, None))
    # Leave shared value/reference nodes intact. Other statements may use them.
    other_values = {
        v
        for st in updated.objects(subject, property_uri("", pid))
        for v in updated.objects(st, property_uri("statement/", pid))
    }
    if old_value not in other_values:
        updated.remove((subject, property_uri("direct/", pid), old_value))


def create_price_offer(updated, target, claim, request, operation, identifiers):
    """Create an offer linked by P24; its P25 price is added by the caller."""
    offer = next(identifiers)
    updated.add((offer, RDF.type, APP.Offer))
    updated.add((offer, RDFS.label, Literal(
        "Reviewed offer for " + request.name.strip(), lang="en"
    )))
    add_statement_to_graph(
        updated, offer, "P24", target, None,
        claim.evidence, operation, request.source, claim.manual,
    )
    return offer


def add_operation_marker(updated, target, operation):
    """Add a retry marker in memory; it becomes live only when the update is sent."""
    updated.add((operation, RDF.type, APP.ConfirmedChange))
    updated.add((operation, APP.target, target))
    updated.add(
        (
            operation,
            PROV.generatedAtTime,
            Literal(datetime.now(timezone.utc).isoformat(), datatype=XSD.dateTime),
        )
    )
