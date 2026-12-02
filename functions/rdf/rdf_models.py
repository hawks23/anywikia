"""Rules for reviewed RDF edits. No network calls or live graph writes happen here.

Read validate_claim_value first: it checks the property, then dispatches to
quantity, entity or text validation. Pydantic classes check request structure;
the validation functions check whether its values are safe to store.

This is all part of typechecking for the temporary copy of the index before writing the change.
"""

import re
from decimal import Decimal, InvalidOperation
from typing import Literal as Choice
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field
from rdflib import Literal, Namespace, URIRef, XSD

from functions.extract.pydantic_models import PROPERTY_FIELDS, property_definitions

COUNT_PROPERTIES = {
    "P1",
    "P8",
    "P10",
    "P12",
    "P13",
    "P14",
    "P15",
    "P20",
    "P21",
    "P22",
    "P29",
}

KB = Namespace("https://keyboards.wikibase.cloud/entity/")
BASE = "https://keyboards.wikibase.cloud/"
WB = Namespace("http://wikiba.se/ontology#")
APP = Namespace("urn:anywikia:")
PROV = Namespace("http://www.w3.org/ns/prov#")
UNIT_BASE = "http://www.wikidata.org/entity/"
UNITS = {
    "mm": "Q174789",
    "cm": "Q174728",
    "m": "Q11573",
    "g": "Q41803",
    "kg": "Q11570",
    "W": "Q25236",
    "DKK": "Q25417",
    "EUR": "Q4916",
    "USD": "Q4917",
    "GBP": "Q25224",
}
UNIT_CHOICES = {
    "P2": ["mm", "cm", "m"],
    "P3": ["mm", "cm", "m"],
    "P4": ["mm", "cm", "m"],
    "P7": ["g", "kg"],
    "P16": ["W"],
    "P25": ["DKK", "EUR", "USD", "GBP"],
}
class ClaimEdit(BaseModel):
    """One selected property edit; a replacement identifies its original statement."""
    model_config = ConfigDict(extra="forbid")
    property_id: str
    value: str = Field(max_length=4000)
    unit: str | None = Field(default=None, max_length=80)
    value_id: str | None = None
    value_confirmed: bool = False
    create_value_entity: bool = False
    action: Choice["add", "replace"] = "add"
    statement: str | None = None
    expected_version: str | None = (
        None  # From GET /entities/{qid}; required for replacement.
    )
    evidence: str = Field(default="", max_length=20000)
    manual: bool = False


class WriteRequest(BaseModel):
    """Domain input for saving one confirmed keyboard and its selected claims."""
    model_config = ConfigDict(extra="forbid")
    mode: Choice["existing", "new"]
    confirmed: bool = False
    target_id: str | None = None
    name: str = Field(min_length=1, max_length=250)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    source: str = Field(default="", max_length=20000)
    claims: list[ClaimEdit] = Field(min_length=1, max_length=100)


def entity_uri(qid):
    """Validate a local QID before constructing its RDF URI."""
    if not isinstance(qid, str) or not re.fullmatch(r"Q[1-9][0-9]*", qid):
        raise ValueError("Choose a valid local entity ID.")
    return KB[qid]


def property_catalog():
    """Return the trusted editable-property definitions used by API and browser."""
    definitions = property_definitions()
    return [
        dict(
            field=field,
            property_id=pid,
            label=label,
            value_type=definitions[pid]["wikibase_value_type"],
            units=UNIT_CHOICES.get(pid, []),
            count=pid in COUNT_PROPERTIES,
        )
        for field, (pid, label) in PROPERTY_FIELDS.items()
    ]


def validate_claim_value(claim, graph):
    """Check one claim and return (RDF value, unit URI or None).

    This is validation and conversion in memory, not a QLever write.
    Find the supported property, then convert its value by datatype.
    """
    spec = find_property(claim.property_id)
    value = claim.value.strip()
    if not value:
        raise ValueError(f"{spec['label']}: enter a value or omit this claim.")

    if spec["value_type"] == "Quantity":
        return validate_quantity_value(claim, spec, value)
    # Only quantities have units. Check this once for all other types.
    if claim.unit and claim.unit.strip():
        raise ValueError(f"{spec['label']}: this property does not take a unit.")
    if spec["value_type"] == "WikibaseItem":
        return validate_entity_value(claim, spec, value, graph)
    return validate_text_value(claim, spec, value)


def find_property(property_id):
    """Find a supported property in our fixed local dataset's catalog."""
    for spec in property_catalog():
        if spec["property_id"] == property_id:
            return spec
    raise ValueError("Unsupported property; choose one from the property dropdown.")


def validate_quantity_value(claim, spec, value):
    """Check the amount and allowed unit; keep decimal precision without conversion."""
    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Invalid numeric value.") from error
    # Reject NaN/infinity, negative amounts and excessively large expansions.
    if not amount.is_finite() or amount < 0 or abs(amount.adjusted()) > 100:
        raise ValueError(
            f"{spec['label']}: enter a finite nonnegative number of reasonable size."
        )
    unit = (claim.unit or "").strip()
    if spec["count"]:
        if amount != amount.to_integral_value():
            raise ValueError(f"{spec['label']}: counts must be whole numbers.")
        # Counts are dimensionless: ignore labels such as "keys" or "ports".
        unit_uri = URIRef(UNIT_BASE + "Q199")
    else:
        if unit not in spec["units"]:
            raise ValueError(
                f"{spec['label']}: choose a unit from {', '.join(spec['units'])}."
            )
        if claim.property_id in {"P2", "P3", "P4", "P7"} and amount == 0:
            raise ValueError(f"{spec['label']}: measurement must be positive.")
        unit_uri = URIRef(UNIT_BASE + UNITS[unit])
    return Literal(format(amount, "f"), datatype=XSD.decimal), unit_uri


def validate_entity_value(claim, spec, value, graph):
    """Require explicit confirmation and an entity that exists in this graph."""
    if not claim.value_confirmed or not claim.value_id:
        raise ValueError(
            f"{spec['label']}: '{value}' needs a confirmed value entity. Search for an existing entity or explicitly choose to create a new one. The keyboard ID is generated automatically."
        )
    target = entity_uri(claim.value_id)
    if not any(graph.triples((target, None, None))):
        raise ValueError(
            f"{spec['label']}: search and confirm an existing local value entity."
        )
    return target, None


def validate_text_value(claim, spec, value):
    """Convert URLs to URI terms and other text to RDF literals."""
    if spec["value_type"] == "Url":
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or any(c.isspace() for c in value)
            or any(c in value for c in '<>"{}|\\^`')
        ):
            raise ValueError("URL must be a valid http or https address.")
        return URIRef(value), None
    if spec["value_type"] == "ExternalId" and not re.fullmatch(r"Q[1-9][0-9]*", value):
        raise ValueError(
            "Wikidata item must have the form Q123; existence is not verified online."
        )
    # Plain text and media filenames are stored as reviewed text.
    return Literal(value), None
