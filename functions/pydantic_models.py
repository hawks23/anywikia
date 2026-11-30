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

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SourceClaim(BaseModel):
    """LLM-selected supporting sentences, retained as context for human review."""

    model_config = ConfigDict(extra="forbid")
    evidence: str = Field(
        min_length=1,
        description=(
            'A short group of supporting sentences from the input for this claim. Include enough '
            'context to identify the keyboard, including pronoun referents. Keep it concise; do not '
            'invent supporting information. Example source: "The X9 is a digital piano. It weighs 12 '
            'kg." Expected evidence: "The X9 is a digital piano. It weighs 12 kg." Include the '
            'antecedent when a pronoun identifies the instrument.'
            ' If no supporting source context exists for a claim, omit the claim rather than inventing evidence.'
        ),
    )


class QuantityClaim(SourceClaim):
    """Finite decimal amount and its source unit, without conversion or inference."""

    value: Decimal = Field(
        allow_inf_nan=False,
        description=(
            'Numeric amount explicitly stated in the input, without the unit. Preserve decimal '
            'precision; do not convert units, calculate, or copy database values. Example source: "X9 '
            'weighs 12.50 kg." Expected value: "12.50". Source "six-voice polyphony" gives value "6", '
            'with the unit in its separate field. Never output "12.50 kg", "yes", "no", true or false '
            'as a number. If a count is not stated, omit the entire claim from its property list.'
            ' If a value of this required type cannot be extracted from the source, omit the entire claim; return [] for its property when no supported claims remain. Do not output a placeholder, null value, or guessed default.'
        ),
    )
    unit: str | None = Field(
        description=(
            'Unit exactly as written in the input (for example mm, cm, kg or keys). Use null if no unit '
            'is stated. Never supply a unit from general knowledge. Example source: "X9 weighs 12.50 '
            'kg." Expected unit: "kg". Source "X9 polyphony: 64" gives unit null. For an explicit '
            'compound "six-voice", output "voice". Never invent a unit or use the string "null".'
        )
    )


class EntityClaim(SourceClaim):
    """The source name of an entity; matching its QID is a separate operation."""

    value: str = Field(
        min_length=1,
        description=(
            'Entity name or class term supported by the source. Preserve the name; do not replace it '
            'with a QID or infer it from background knowledge. Example source: "Acme manufactures the '
            'X9." Expected value: "Acme", not an invented QID. Source "The X9 is black" gives color '
            'value "black".'
            ' If a value of this required type cannot be extracted from the source, omit the entire claim; return [] for its property when no supported claims remain. Do not output a placeholder, null value, or guessed default.'
        ),
    )


class TextClaim(SourceClaim):
    """A text value or identifier copied from the source, not constructed."""

    value: str = Field(
        min_length=1,
        description=(
            'Text, URL, or identifier explicitly supplied by the input. Preserve it as written; do not '
            'invent links, filenames, or identifiers. Example source: "The X9 product page is '
            'https://example.com/x9." Expected value: "https://example.com/x9". Only extract the '
            'supplied text; do not construct missing identifiers or URLs.'
            ' If a value of this required type cannot be extracted from the source, omit the entire claim; return [] for its property when no supported claims remain. Do not output a placeholder, null value, or guessed default.'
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
            'Full musical keyboard model name from the source. Keep model variants separate. Resolve '
            'pronouns only when the referent is clear. Example source: "The Acme X9 Pro has 61 keys." '
            'Expected name: "Acme X9 Pro". Keep "Acme X9" and "Acme X9 Pro" as separate records if both '
            'are described.'
            ' If no musical keyboard model name is supported by the source, omit that entity rather than inventing a name.'
        ),
    )
    keys: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P1 keys: number of physical keys on this instrument. Exclude computer keyboards, polyphony '
            'counts, and specifications of other variants. Example source: "The X9 has 61 keys.". '
            'Expected keys: [{"value": "61", "unit": "keys", "evidence": "The X9 has 61 keys."}]. '
            'Polyphony alone gives no key count; return [].'
            ' If the source does not explicitly support a value of the required type for keys, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    width: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P2 physical width of the instrument itself. Exclude cases, stands, packaging and shipping '
            'dimensions. Preserve each source measurement. Example source: "The X9 is 1100 mm wide.". '
            'Expected width: [{"value": "1100", "unit": "mm", "evidence": "The X9 is 1100 mm wide."}]. '
            'A shipping-box width alone gives output []. Do not reorder unlabeled dimensions.'
            ' If the source does not explicitly support a value of the required type for width, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    depth: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P3 physical front-to-back depth of the instrument. Do not confuse with width or height; '
            'exclude packaging and accessories. Example source: "The X9 has a depth of 30 cm.". '
            'Expected depth: [{"value": "30", "unit": "cm", "evidence": "The X9 has a depth of 30 '
            'cm."}]. A packaging depth alone gives output [].'
            ' If the source does not explicitly support a value of the required type for depth, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    height: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P4 physical height of the instrument itself, not its stand, case or rack. Example source: '
            '"The X9 is 120 mm high without its stand.". Expected height: [{"value": "120", "unit": '
            '"mm", "evidence": "The X9 is 120 mm high without its stand."}]. A stand height alone gives '
            'output [].'
            ' If the source does not explicitly support a value of the required type for height, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    url: list[TextClaim] = Field(
        default_factory=list,
        description=(
            'P5 URL explicitly associated with this instrument in the source. Do not construct a '
            'product URL or assign unrelated links. Example source: "The X9 product page is '
            'https://example.com/x9.". Expected url: [{"value": "https://example.com/x9", "evidence": '
            '"The X9 product page is https://example.com/x9."}]. If no explicit product URL is '
            'supplied, output [].'
            ' If the source does not explicitly support a value of the required type for url, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    manufacturer: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            'P6 maker of the instrument explicitly identified in the source. Do not substitute a '
            'seller, retailer, distributor or accessory maker. Example source: "Acme manufactures the '
            'X9.". Expected manufacturer: [{"value": "Acme", "evidence": "Acme manufactures the X9."}]. '
            'Source "Acme X9 has 61 keys" alone gives output []; do not infer its maker from its name.'
            ' If the source does not explicitly support a value of the required type for manufacturer, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    weight: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P7 weight of the instrument alone. Exclude cases, shipping bundles and accessories. Keep '
            'conflicting weights as separate evidence-bearing claims. Example source: "The X9 weighs '
            '12.50 kg without its case.". Expected weight: [{"value": "12.50", "unit": "kg", '
            '"evidence": "The X9 weighs 12.50 kg without its case."}]. Keep two contradictory '
            'instrument weights as two claims; do not average them.'
            ' If the source does not explicitly support a value of the required type for weight, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    polyphony: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P8 polyphony: simultaneous notes/voices explicitly stated for this instrument. Do not '
            'confuse with physical keys or preset counts. Example source: "The X9 has six-voice '
            'polyphony.". Expected polyphony: [{"value": "6", "unit": "voice", "evidence": "The X9 has '
            'six-voice polyphony."}]. Express explicit number words as decimal amounts. Never output '
            '"six-voice" as value. Source "polyphonic" alone gives output [].'
            ' If the source does not explicitly support a value of the required type for polyphony, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    color: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            'P9 color explicitly stated for this keyboard. Do not infer from a model name or assign the '
            'color of its case or accessories. Example source: "The X9 is available in black.". '
            'Expected color: [{"value": "black", "evidence": "The X9 is available in black."}]. A black '
            'case does not establish the instrument color; output [].'
            ' If the source does not explicitly support a value of the required type for color, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    loudspeakers: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P10 number of built-in loudspeakers. Exclude external speakers. Do not invent a count from '
            'a vague statement about sound output. Example source: "The X9 has 2 built-in speakers.". '
            'Expected loudspeakers: [{"value": "2", "unit": "speakers", "evidence": "The X9 has 2 '
            'built-in speakers."}]. Source "built-in speakers: yes" gives output []; presence is not a '
            'count.'
            ' If the source does not explicitly support a value of the required type for loudspeakers, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    instance_of: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            'P11 instrument class explicitly stated, such as digital piano or synthesizer. Do not '
            'classify from background knowledge alone. Example source: "The X9 is a digital piano.". '
            'Expected instance_of: [{"value": "digital piano", "evidence": "The X9 is a digital '
            'piano."}]. Do not classify an instrument using outside knowledge; absent explicit class '
            'gives output [].'
            ' If the source does not explicitly support a value of the required type for instance_of, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    midi_in: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P12 number of MIDI input connections explicitly stated. General MIDI support does not '
            'establish a count; distinguish input from output. Example source: "The X9 has 2 MIDI input '
            'ports.". Expected midi_in: [{"value": "2", "unit": "ports", "evidence": "The X9 has 2 MIDI '
            'input ports."}]. Source "X9 MIDI IN: yes" or "X9 MIDI IN: no" gives output []. These are '
            'availability flags, not counts. Never output yes/no, true/false, or convert them to 1/0. '
            'An explicit numeric count of 0 may be retained.'
            ' If the source does not explicitly support a value of the required type for midi_in, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    headphone_outputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P13 number of headphone outputs explicitly stated for this instrument. Example source: '
            '"The X9 has 2 headphone outputs.". Expected headphone_outputs: [{"value": "2", "unit": '
            '"outputs", "evidence": "The X9 has 2 headphone outputs."}]. Source "X9 headphone outputs: '
            'yes" or "X9 headphone outputs: no" gives output []. These are availability flags, not '
            'counts. Never output yes/no, true/false, or convert them to 1/0. An explicit numeric count '
            'of 0 may be retained.'
            ' If the source does not explicitly support a value of the required type for headphone_outputs, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    midi_out: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P14 number of MIDI output connections explicitly stated; not MIDI inputs. Example source: '
            '"The X9 has 1 MIDI output port.". Expected midi_out: [{"value": "1", "unit": "port", '
            '"evidence": "The X9 has 1 MIDI output port."}]. Source "X9 MIDI OUT: yes" or "X9 MIDI OUT: '
            'no" gives output []. These are availability flags, not counts. Never output yes/no, '
            'true/false, or convert them to 1/0. An explicit numeric count of 0 may be retained.'
            ' If the source does not explicitly support a value of the required type for midi_out, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    midi_through: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P15 number of MIDI through connections explicitly stated; do not infer from MIDI '
            'input/output support. Example source: "The X9 has 1 MIDI THRU port.". Expected '
            'midi_through: [{"value": "1", "unit": "port", "evidence": "The X9 has 1 MIDI THRU '
            'port."}]. Source "X9 MIDI THRU: yes" or "X9 MIDI THRU: no" gives output []. These are '
            'availability flags, not counts. Never output yes/no, true/false, or convert them to 1/0. '
            'An explicit numeric count of 0 may be retained.'
            ' If the source does not explicitly support a value of the required type for midi_through, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    power_consumption: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P16 power consumption of the instrument. Do not substitute amplifier output power, supply '
            'voltage, or an accessory\'s rating. Example source: "The X9 consumes 18 W.". Expected '
            'power_consumption: [{"value": "18", "unit": "W", "evidence": "The X9 consumes 18 W."}]. '
            'Source "amplifier output: 18 W" alone gives output [].'
            ' If the source does not explicitly support a value of the required type for power_consumption, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    wikidata_item: list[TextClaim] = Field(
        default_factory=list,
        description=(
            'P17 public Wikidata identifier explicitly supplied for this keyboard. This is an '
            'ExternalId string, not a guessed local QID. Example source: "The X9 has Wikidata '
            'identifier Q123.". Expected wikidata_item: [{"value": "Q123", "evidence": "The X9 has '
            'Wikidata identifier Q123."}]. Never guess an identifier; absent identifier gives output '
            '[].'
            ' If the source does not explicitly support a value of the required type for wikidata_item, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    image: list[TextClaim] = Field(
        default_factory=list,
        description=(
            'P18 CommonsMedia filename explicitly identifying an image of this keyboard. Do not invent '
            'a filename or turn a generic image URL into one. Example source: "The Commons image '
            'filename for the X9 is X9_front.jpg.". Expected image: [{"value": "X9_front.jpg", '
            '"evidence": "The Commons image filename for the X9 is X9_front.jpg."}]. A generic '
            'photograph or URL without a Commons filename gives output [].'
            ' If the source does not explicitly support a value of the required type for image, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    country: list[EntityClaim] = Field(
        default_factory=list,
        description=(
            "P19 country explicitly related to this keyboard itself. A manufacturer's headquarters or a "
            "seller's location alone does not establish this claim. Skip ambiguous country "
            'relationships rather than guessing their meaning. Example source: "The X9 is made in '
            'Denmark.". Expected country: [{"value": "Denmark", "evidence": "The X9 is made in '
            'Denmark."}]. Source "Acme is headquartered in Denmark" alone gives output [].'
            ' If the source does not explicitly support a value of the required type for country, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    audio_outputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P20 number of audio outputs explicitly stated; distinguish outputs from inputs and do not '
            'calculate counts from vague connectivity descriptions. Example source: "The X9 has 2 audio '
            'outputs.". Expected audio_outputs: [{"value": "2", "unit": "outputs", "evidence": "The X9 '
            'has 2 audio outputs."}]. Source "X9 audio outputs: yes" or "X9 audio outputs: no" gives '
            'output []. These are availability flags, not counts. Never output yes/no, true/false, or '
            'convert them to 1/0. An explicit numeric count of 0 may be retained.'
            ' If the source does not explicitly support a value of the required type for audio_outputs, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    microphone_inputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P21 number of microphone inputs explicitly stated for the instrument. Example source: "The '
            'X9 has 1 microphone input.". Expected microphone_inputs: [{"value": "1", "unit": "input", '
            '"evidence": "The X9 has 1 microphone input."}]. Source "X9 microphone inputs: yes" or "X9 '
            'microphone inputs: no" gives output []. These are availability flags, not counts. Never '
            'output yes/no, true/false, or convert them to 1/0. An explicit numeric count of 0 may be '
            'retained.'
            ' If the source does not explicitly support a value of the required type for microphone_inputs, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    audio_inputs: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P22 number of audio inputs explicitly stated; distinguish from outputs. Example source: '
            '"The X9 has 2 audio inputs.". Expected audio_inputs: [{"value": "2", "unit": "inputs", '
            '"evidence": "The X9 has 2 audio inputs."}]. Source "X9 audio inputs: yes" or "X9 audio '
            'inputs: no" gives output []. These are availability flags, not counts. Never output '
            'yes/no, true/false, or convert them to 1/0. An explicit numeric count of 0 may be '
            'retained.'
            ' If the source does not explicitly support a value of the required type for audio_inputs, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    price: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P25 price explicitly stated for this keyboard. Extract the numeric amount and currency '
            'exactly as stated, with null if absent. Do not infer currency from location or ambiguous '
            'symbols. Preserve separate offers/prices and their seller/date context in evidence. '
            'Exclude accessory prices; do not convert currencies or calculate discounts. Example '
            'source: "Shop A offers the X9 for 7999 DKK on 1 November 2026.". Expected price: '
            '[{"value": "7999", "unit": "DKK", "evidence": "Shop A offers the X9 for 7999 DKK on 1 '
            'November 2026."}]. Source "X9 costs 7999" gives value "7999", unit null. Do not guess '
            'currency from a bare symbol.'
            ' If the source does not explicitly support a value of the required type for price, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
        ),
    )
    usb_type_b: list[QuantityClaim] = Field(
        default_factory=list,
        description=(
            'P29 number of USB Type B connections explicitly stated. General USB support does not '
            'establish the connector type or number. Example source: "The X9 has 1 USB Type B port.". '
            'Expected usb_type_b: [{"value": "1", "unit": "port", "evidence": "The X9 has 1 USB Type B '
            'port."}]. Source "X9 USB Type B: yes" or "X9 USB Type B: no" gives output []. These are '
            'availability flags, not counts. Never output yes/no, true/false, or convert them to 1/0. '
            'An explicit numeric count of 0 may be retained.'
            ' If the source does not explicitly support a value of the required type for usb_type_b, return [] for this property. Omit unsupported claims; never guess, invent a default, or force incompatible text into the required type.'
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
    path = Path(__file__).resolve().parents[1] / "property_list.json"
    return {p["property_id"]: p for p in json.loads(path.read_text())["properties"]}


class Extraction(BaseModel):
    """One record per keyboard; unsupported or absent facts stay unfilled."""

    model_config = ConfigDict(extra="forbid")
    entities: list[KeyboardExtraction] = Field(
        description=(
            'Named musical keyboards described by the input. Return an empty list if none qualify. For '
            'unmentioned properties return empty lists. Preserve multiple or conflicting claims '
            'separately; never choose a winner. Example source: "This computer keyboard has RGB '
            'lighting." Expected entities: []. Source "The X9 is a digital piano" gives one entity '
            'named "X9", instance_of [{"value":"digital piano","evidence":"The X9 is a digital '
            'piano"}], and [] for every other property. Examples illustrate formatting only; never copy '
            'their facts into unrelated output.'
            ' Extract only source-supported values of the required field types. If a property has no such value, return []; if no named musical keyboard qualifies, return entities: []. Do not fill fields merely to satisfy the schema.'
        )
    )
