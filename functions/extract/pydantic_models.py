"""Typed source-extraction models for keyboard properties in property_list.json.

Field descriptions are extraction instructions, not constraints asserted by RDF.
Each property holds a list so repeated or conflicting claims retain their own
evidence. Empty lists mean no claim was extracted, not that a value is zero.
Quantity values use Decimal, matching the snapshot's xsd:decimal representation
even for counts. Entity-valued properties contain source names, never guessed IDs.
Offer, seller and stored-query records are outside this model. Price is retained
as a source claim for review, not as a universal price for a keyboard model.
"""

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator


class SourceClaim(BaseModel):
    """LLM-selected supporting sentences, retained as context for human review."""

    model_config = ConfigDict(extra="forbid")
    evidence: str = Field(
        min_length=1,
        description=(
            "Quote the source wording that connects this keyboard, property and value. For a table, "
            "include the relevant model header, row label and cell. For a pronoun, include its "
            "antecedent. Keep separate evidence for conflicting claims. Omit a claim if you cannot "
            "support it."
        ),
    )


class QuantityClaim(SourceClaim):
    """Finite decimal amount and its source unit, without conversion or inference."""

    # CampusAI returns a decimal string. Pydantic checks and converts it locally.
    value: Annotated[Decimal, WithJsonSchema({"type": "string"})] = Field(
        allow_inf_nan=False,
        description=(
            "Only the finite decimal amount explicitly stated for this property. Write number words "
            "as digits (six voices gives 6). Keep precision and put units in the unit field. Product "
            "codes, action names, yes/no flags, connector sizes and numbers describing another "
            "feature cannot supply a missing amount. Omit that claim. Do not calculate totals, "
            "convert units or guess counts. Put a single decimal in value; keep the original "
            "product wording or compound specification in evidence."
        ),
    )
    unit: str | None = Field(
        description=(
            "Copy the unit attached to this amount, including a unit given in the table heading. For "
            "12.50 kg use kg; for six-voice polyphony use voice. Use null when the unit is absent. "
            "In a labeled count such as Built-in speakers: 12cm x 2, the counted unit is speakers; "
            "cm belongs to the diameter."
        )
    )


class EntityClaim(SourceClaim):
    """The source name of an entity; matching its QID is a separate operation."""

    value: str = Field(
        min_length=1,
        description=(
            "Copy the source name or class term that fills this relationship, such as the named maker "
            "or the stated instrument color. Omit names belonging to the shop, an accessory or a "
            "different model. Entity matching happens later; never invent an ID."
        ),
    )


class TextClaim(SourceClaim):
    """A text value or identifier copied from the source, not constructed."""

    value: str = Field(
        min_length=1,
        description=(
            "Copy the specific text requested by the property: the printed product URL, public "
            "Wikidata identifier or Commons image filename. A link caption or photo credit alone "
            "supplies none of these. Never construct a missing value."
        ),
    )


class KeyboardExtraction(BaseModel):
    """One named keyboard and its supported source claims, grouped by property."""

    model_config = ConfigDict(extra="forbid")

    @field_validator(
        "midi_in", "midi_out", "midi_through", "headphone_outputs",
        "audio_inputs", "audio_outputs", "microphone_inputs", "usb_type_b",
        mode="before",
    )
    @classmethod
    def omit_presence_only_counts(cls, claims):
        """A yes/no availability flag is not a port count; preserve numeric claims."""
        if not isinstance(claims, list):
            return claims
        return [
            claim for claim in claims
            if not (
                isinstance(claim, dict)
                and (
                    isinstance(claim.get("value"), bool)
                    or str(claim.get("value", "")).strip().casefold()
                    in {"yes", "no", "true", "false"}
                )
            )
        ]

    name: str = Field(
        min_length=1,
        description=(
            "Full musical keyboard model name as presented, including variant suffixes. A shop "
            "heading such as Digital pianos, an accessory SKU or a branded key action such as GHS is "
            "not a model name. Keep variants separate and omit unnamed instruments."
        ),
    )
    keys: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Total number of physical playable keys on this instrument. Use an explicitly stated "
            "whole count. For '88 keys; GHS Matte Black Keys', return exactly one claim with value 88 "
            "and unit keys. Keep the action and finish in the evidence for that claim. For 'GHS Matte Black Keys' alone return []. Weighted, hammer action, "
            "touch sensitivity, key finish and size describe the keys but give no count. Never use a "
            "model number, polyphony, octave range or number of black keys as the total."
        ),
    )
    width: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Overall left-to-right width of the instrument. Use a labeled width or the W component "
            "when a dimension order such as W x D x H is explicit. Exclude individual key width, "
            "carton dimensions and stand width. An unlabeled sequence of dimensions gives no width "
            "claim."
        ),
    )
    depth: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Overall front-to-back depth of the instrument. Use a labeled depth or the D component in "
            "an explicitly ordered dimension list. Exclude cabinet measurements for another product, "
            "shipping depth, key travel and effects depth. Do not assume the order of three numbers."
        ),
    )
    height: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Vertical height of the instrument itself. Use the labeled height or H in an explicitly "
            "ordered dimension list. Stand adjustment ranges, bench height and shipping height belong "
            "to other objects. Retain measurement conditions such as 'without music rest' in "
            "evidence."
        ),
    )
    url: list[TextClaim] = Field(
        default_factory=list,
        description=(
            "Copy a URL explicitly identified with this model, such as its product page. Exclude "
            "unrelated store homepages, accessory pages, photo links and links to other models. A "
            "model name or 'click here' without a URL gives []."
        ),
    )
    manufacturer: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            "Named organization explicitly identified as the instrument's maker, e.g. 'Manufacturer: "
            "Yamaha'. A brand in a model name alone, a retailer's byline, a distributor or the maker "
            "of a bundled pedal does not establish this relationship."
        ),
    )
    weight: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Weight of the instrument itself with its stated unit and original precision. Keep "
            "conditions and conflicting measurements in evidence. Exclude package/shipping weight, "
            "stand load capacity and phrases such as 'weighted keys' or 'lightweight' without a "
            "measured weight."
        ),
    )
    polyphony: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit number of notes or voices that can sound simultaneously. 'Six-voice polyphony' "
            "gives value 6 and unit voice. Keep conditions such as 'up to' in evidence. A library of "
            "500 voices, multitimbral parts, a key count or the word polyphonic alone gives no "
            "polyphony count."
        ),
    )
    color: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            "Stated color or color option for the instrument body. 'Body finish: matte black' "
            "supports black; 'GHS Matte Black Keys' describes the keys alone and gives []. Exclude "
            "accessory colors, display colors and guesses from variant codes."
        ),
    )
    loudspeakers: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Count the built-in speakers. In a row labeled 'Built-in speakers: 12cm x 2', "
            "12cm is the diameter and 2 is the count: use value '2', unit 'speakers'. "
            "A diameter alone, an unlabeled size expression, 'speakers: yes', external speakers, "
            "or 'Amplifier output: 20 W x 2' supplies no count. Skip such entries; keep any "
            "explicit built-in speaker count elsewhere for the same instrument."
        ),
    )
    instance_of: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit musical instrument class such as digital piano, organ or synthesizer. 'Concert "
            "grand sound' can name a preset; 'piano-style keys' describes an action. Neither "
            "classifies the instrument as a piano."
        ),
    )
    midi_in: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of MIDI IN connections on the instrument. Ignore number of MIDI channels, "
            "pin count, MIDI OUT/THRU and generic MIDI or USB-MIDI support. '5-pin MIDI IN' gives the "
            "connector design only; '1 MIDI IN (5-pin)' gives 1."
        ),
    )
    headphone_outputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit number of headphone outputs. '2 headphone jacks (6.35 mm)' gives 2. Plug "
            "diameter, stereo channels, included headphones and generic audio outputs give no "
            "headphone count."
        ),
    )
    midi_out: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of MIDI OUT connections. '1 MIDI OUT' gives 1. MIDI channels, connector "
            "pins, MIDI IN/THRU and generic transmit support do not supply a count of OUT "
            "connections."
        ),
    )
    midi_through: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of MIDI THRU connections that pass MIDI onward. A MIDI OUT count, a "
            "routing feature called soft thru, pin count or 'THRU supported' alone gives []."
        ),
    )
    power_consumption: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Electrical power the instrument consumes, e.g. 'power consumption: 18 W'. Keep "
            "conditions such as standby in evidence. Exclude speaker output wattage, adapter "
            "capacity, volts and amps. An amplifier rated 20 W x 2 supplies no consumption "
            "claim. Never calculate watts from an output or adapter rating."
        ),
    )
    wikidata_item: list[TextClaim] = Field(
        default_factory=list,
        description=(
            "Public Wikidata Q identifier explicitly provided for this instrument. Copy the Q "
            "identifier. Exclude local Keyboards Wikibase IDs, model codes, serial numbers, seller "
            "SKUs and Wikidata IDs of the maker."
        ),
    )
    image: list[TextClaim] = Field(
        default_factory=list,
        description=(
            "Explicit Commons media filename for an image of this model, e.g. X9_front.jpg identified "
            "as its Commons file. Product gallery URLs, PDF manuals, thumbnails, captions and photo "
            "credits alone give []. Never derive a filename from a web address."
        ),
    )
    country: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            "Country explicitly attributed to the instrument, e.g. 'Made in Denmark'. Keep the "
            "relationship in evidence. A shop address, delivery destination, currency, manufacturer "
            "headquarters or menu language alone gives []."
        ),
    )
    audio_outputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of audio outputs, e.g. '2 line outputs'. Exclude audio inputs, dedicated "
            "headphone counts and MIDI OUT. Stereo, L/R labels and jack diameters alone do not state "
            "a numerical count."
        ),
    )
    microphone_inputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of microphone inputs, e.g. '1 mic input'. A bundled microphone, built-in "
            "microphone, phantom power voltage, jack diameter or microphone effects give no input "
            "count."
        ),
    )
    audio_inputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of audio inputs, e.g. '2 line inputs'. Exclude audio outputs, MIDI IN and "
            "dedicated mic counts. 'Stereo AUX IN, 3.5 mm' describes the signal and connector size "
            "without stating a count."
        ),
    )
    price: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Quoted purchase price for this keyboard with the currency as stated. Keep separate "
            "offers and their seller/date context. Use null for missing or ambiguous currency. "
            "Exclude shipping fees, savings, monthly installments and accessory prices. Never "
            "calculate a price from a discount."
        ),
    )
    usb_type_b: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            "Explicit count of USB Type B connectors. '1 USB Type B port' gives 1. USB 2.0 is a "
            "version, and USB to Host or USB-MIDI alone gives neither connector type nor count. "
            "Exclude Type A/C ports."
        ),
    )


# Explicit mapping keeps Python-safe field names aligned with local RDF labels.
# This identifies properties only; this module performs no entity resolution.
PROPERTY_FIELDS = {
    "keys": ("P1", "keys"),
    "width": ("P2", "width"),
    "depth": ("P3", "depth"),
    "height": ("P4", "height"),
    "url": ("P5", "URL"),
    "manufacturer": ("P6", "manufacturer"),
    "weight": ("P7", "weight"),
    "polyphony": ("P8", "polyphony"),
    "color": ("P9", "color"),
    "loudspeakers": ("P10", "loudspeakers"),
    "instance_of": ("P11", "instance of"),
    "midi_in": ("P12", "MIDI in"),
    "headphone_outputs": ("P13", "headphone outputs"),
    "midi_out": ("P14", "MIDI out"),
    "midi_through": ("P15", "MIDI through"),
    "power_consumption": ("P16", "power consumption"),
    "wikidata_item": ("P17", "Wikidata item"),
    "image": ("P18", "image"),
    "country": ("P19", "country"),
    "audio_outputs": ("P20", "audio outputs"),
    "microphone_inputs": ("P21", "microphone inputs"),
    "audio_inputs": ("P22", "audio inputs"),
    "price": ("P25", "price"),
    "usb_type_b": ("P29", "USB Type B"),
}


@lru_cache(maxsize=1)
def property_definitions() -> dict:
    """Load the checked-in RDF catalog once per process; no endpoint request."""
    path = Path(__file__).resolve().parents[2] / "property_list.json"
    return {p["property_id"]: p for p in json.loads(path.read_text())["properties"]}


class Extraction(BaseModel):
    """One record per keyboard; unsupported or absent facts stay unfilled."""

    model_config = ConfigDict(extra="forbid")
    entities: list[KeyboardExtraction] = Field(
        description=(
            "One record per named musical keyboard described in the passage. In a comparison table, "
            "use each model's own column. Exclude computer keyboards, accessories, keyless modules "
            "and products only mentioned as compatible. Return [] when there is no qualifying "
            "instrument. For each property keep all explicitly supported claims, including conflicts, "
            "with separate evidence. Use [] when none qualify."
        )
    )
