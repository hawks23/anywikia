"""Offline checks for the typed extraction schema."""
import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError
from openai.lib._pydantic import to_strict_json_schema
from functions.extract.pydantic_models import (
    Extraction, KeyboardExtraction, QuantityClaim, EntityClaim, TextClaim,
    PROPERTY_FIELDS,
)


class ModelTests(unittest.TestCase):
    def test_polyphony_numeric_output_from_llm_json(self):
        for value, number, unit in [("six-voice", "6", "voice"), ("16-note", "16", "note"), ("sixty-four voices", "64", "voices")]:
            with self.subTest(value=value):
                raw = {"entities": [{"name": "Keyboard", "polyphony": [{"value": number, "unit": unit, "evidence": value}]}]}
                result = Extraction.model_validate_json(json.dumps(raw))
                claim = result.entities[0].polyphony[0]
                self.assertEqual(claim.value, Decimal(number))
                self.assertEqual(claim.unit, unit)
                self.assertEqual(claim.evidence, value)
                self.assertEqual(raw["entities"][0]["polyphony"][0]["value"], number)

    def test_polyphony_nonnumeric_output_rejected(self):
        for value, unit in [("six-voice", None), ("16-note", None), ("sixty-four voices", None), ("six or eight voices", None), ("up to 16 notes", None), ("six-voice", "kg"), ("many voices", None)]:
            with self.subTest(value=value, unit=unit), self.assertRaises(ValidationError):
                KeyboardExtraction(name="Keyboard", polyphony=[{"value": value, "unit": unit, "evidence": value}])
        with self.assertRaises(ValidationError):
            QuantityClaim(value="six-voice", unit=None, evidence="six-voice")

    def test_presence_flags_do_not_become_connection_counts(self):
        for field in ("midi_in", "midi_out", "midi_through", "headphone_outputs",
                      "audio_inputs", "audio_outputs", "microphone_inputs", "usb_type_b"):
            with self.subTest(field=field):
                claims = [{"value": value, "unit": None, "evidence": "source"}
                          for value in ("yes", " NO ", True, False, "2")]
                entity = KeyboardExtraction(name="Keyboard", **{field: claims})
                self.assertEqual([c.value for c in getattr(entity, field)], [Decimal("2")])
                self.assertEqual(len(claims), 5)

    def test_decimal_precision_and_unit(self):
        claim = QuantityClaim(value="1385.00100", unit="mm", evidence="width 1385.00100 mm")
        self.assertIsInstance(claim.value, Decimal)
        result = claim.model_dump(mode='json')
        self.assertEqual(result['value'], '1385.00100')
        self.assertEqual(result['unit'], 'mm')

    def test_multiple_conflicting_claims_survive(self):
        source = 'It weighs 10 kg. Another note says 11 kg.'
        claims = [QuantityClaim(value='10', unit='kg', evidence='It weighs 10 kg.'),
                  QuantityClaim(value='11', unit='kg', evidence='Another note says 11 kg.')]
        result = KeyboardExtraction(name='Keyboard', weight=claims).model_dump(mode='json')
        self.assertEqual([r['value'] for r in result['weight']], ['10', '11'])

    def test_absent_properties_and_units_are_not_invented(self):
        entity = KeyboardExtraction(name='Keyboard')
        self.assertTrue(all(getattr(entity, field) == [] for field in PROPERTY_FIELDS))
        self.assertIsNone(QuantityClaim(value='88', unit=None, evidence='88').unit)

    def test_manufacturer_name_stays_string(self):
        claim = EntityClaim(value='Yamaha', evidence='Made by Yamaha.')
        result = claim.model_dump(mode='json')
        self.assertEqual(result['value'], 'Yamaha')

    def test_invalid_quantities_and_unknown_fields_rejected(self):
        for value in ['wide', 'NaN', 'Infinity']:
            with self.assertRaises(ValidationError):
                QuantityClaim(value=value, unit=None, evidence='test')
        with self.assertRaises(ValidationError):
            KeyboardExtraction(name='Keyboard', seller=[])

    def test_model_fields_match_rdf_catalog(self):
        root = Path(__file__).resolve().parents[1]
        catalog = {p['property_id']: p for p in json.loads((root/'property_list.json').read_text())['properties']}
        self.assertEqual(set(KeyboardExtraction.model_fields) - {'name'}, set(PROPERTY_FIELDS))
        for field, (pid, label) in PROPERTY_FIELDS.items():
            prop = catalog[pid]
            self.assertEqual(prop['property_name'], label)
            claim_type = KeyboardExtraction.model_fields[field].annotation.__args__[0]
            expected = QuantityClaim if prop['wikibase_value_type']=='Quantity' else EntityClaim if prop['wikibase_value_type']=='WikibaseItem' else TextClaim
            self.assertIs(claim_type, expected)

    def test_sdk_can_build_strict_schema(self):
        schema = to_strict_json_schema(Extraction)
        json.dumps(schema)
        entity = schema['$defs']['KeyboardExtraction']
        self.assertFalse(entity['additionalProperties'])
        self.assertEqual(set(entity['required']), set(entity['properties']))


if __name__ == '__main__':
    unittest.main()
