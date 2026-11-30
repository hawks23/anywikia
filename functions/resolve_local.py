"""Attach local IDs to source facts; never retrieve replacement fact values."""

import re
import httpx
from rdflib import Literal
from functions.config import SPARQL_ENDPOINT
from functions.pydantic_models import (
    Extraction,
    PROPERTY_FIELDS,
    QuantityClaim,
    property_definitions,
)
from functions.resolved_models import (
    Candidate,
    ResolvedClaim,
    ResolvedProperty,
    ResolvedKeyboard,
    ResolvedExtraction,
)

BASE = "https://keyboards.wikibase.cloud/entity/"


def search_local(label: str) -> list[dict]:
    """Return exact label/alias candidates, not a guessed best match.

    Searches local English, Danish, and untagged labels case-insensitively.
    Raises httpx.HTTPError when QLever cannot answer the query.
    Fetches QID of entity labels/alias where the name is same as extracted entity
    """
    query = f"""
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT DISTINCT ?entity WHERE {{
 ?entity (rdfs:label|skos:altLabel) ?label .
 FILTER(STRSTARTS(STR(?entity), "{BASE}Q"))
 FILTER(LANG(?label) IN ("en", "da", ""))
 FILTER(LCASE(STR(?label)) = LCASE({Literal(label.strip()).n3()}))
}} ORDER BY ?entity
"""
    response = httpx.post(
        SPARQL_ENDPOINT,
        data={"query": query},
        headers={"Accept": "application/sparql-results+json"},
        timeout=20,
    )
    response.raise_for_status()
    matches = {}
    for row in response.json()["results"]["bindings"]:
        identifier = row["entity"]["value"].removeprefix(BASE)
        if re.fullmatch(r"Q[1-9][0-9]*", identifier):
            matches[identifier] = {"id": identifier}
    return list(matches.values())


def resolve_extraction(extraction: Extraction) -> ResolvedExtraction:
    """Resolve the grouped model directly, never passing through flat triples.

    Evidence is carried through for review. Query each keyboard
    name once, and cache successful name searches within this run. Preserve all
    repeated/conflicting claims and candidate IDs; ambiguity is not guessed away.
    Network failures are recorded at the subject or individual value level so a
    failed value lookup does not discard a known subject QID or mapped PID.

    Fetches the rest of the properties of that entity. If the property value is an entity, it fetches the QID of that as well
    """
    definitions = property_definitions()
    result = ResolvedExtraction()
    cache = {}

    def lookup(name, context):
        try:
            if name not in cache:
                cache[name] = [Candidate.model_validate(c) for c in search_local(name)]
            candidates = cache[name]
        except (httpx.HTTPError, ValueError) as error:
            return None, [], [f"{context}: local lookup failed: {error}"]
        if len(candidates) == 1:
            return candidates[0].id, candidates, []
        warning = (
            f"{context}: no local match"
            if not candidates
            else f"{context}: ambiguous matches: {', '.join(c.id for c in candidates)}"
        )
        return None, candidates, [warning]

    for keyboard in extraction.entities:
        qid, candidates, warnings = lookup(keyboard.name, "subject")
        resolved = ResolvedKeyboard(
            name=keyboard.name,
            subject_id=qid,
            subject_candidates=candidates,
            warnings=warnings,
        )
        for field, (pid, label) in PROPERTY_FIELDS.items():
            definition = definitions[pid]
            prop = ResolvedProperty(
                property_id=pid,
                label=label,
                value_type=definition["wikibase_value_type"],
            )
            # Empty properties remain explicit; no claims or units are invented.
            for claim in getattr(keyboard, field):
                item = ResolvedClaim(
                    value=claim.value,
                    evidence=claim.evidence,
                    unit=claim.unit if isinstance(claim, QuantityClaim) else None,
                )
                if prop.value_type == "WikibaseItem":
                    item.value_id, item.value_candidates, item.warnings = lookup(
                        str(claim.value), "value"
                    )
                prop.claims.append(item)
            resolved.properties[field] = prop
        result.entities.append(resolved)
    return result
