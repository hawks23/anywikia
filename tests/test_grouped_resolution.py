"""Grouped enrichment preserves source claims and avoids repeated subject queries."""
import io
import json
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from unittest.mock import patch, call

import httpx
from functions.match import resolve_local
from functions.extract.pydantic_models import Extraction


SOURCE = 'Yamaha P-150 is made by Yamaha, is 999 cm wide, and another note says 1000 cm.'


def extraction(name='Yamaha P-150'):
    return Extraction.model_validate({'entities': [{
        'name': name,
        'width': [{'value': '999', 'unit': 'cm', 'evidence': SOURCE},
                  {'value': '1000', 'unit': 'cm', 'evidence': SOURCE}],
        'manufacturer': [{'value': 'Yamaha', 'evidence': SOURCE}]}]})


class GroupedResolutionTests(unittest.TestCase):
    def test_exact_query_handles_aliases_languages_and_quotes(self):
        from rdflib import Graph, Literal, RDFS, SKOS
        from functions.rdf.rdf_models import KB
        from unittest.mock import Mock
        graph = Graph()
        graph.add((KB.Q1, RDFS.label, Literal('Keyboard', lang='en')))
        graph.add((KB.Q1, SKOS.altLabel, Literal('Quoted "name"', lang='da')))
        graph.add((KB.Q2, RDFS.label, Literal('Quoted "name"', lang='fr')))

        def respond(endpoint, data, **kwargs):
            result = graph.query(data['query'])
            response = Mock()
            response.json.return_value = json.loads(result.serialize(format='json'))
            return response

        with patch.object(resolve_local.httpx, 'post', side_effect=respond):
            self.assertEqual(resolve_local.search_matchName('QUOTED "NAME"'), [{'id':'Q1'}])
            self.assertEqual(resolve_local.search_matchName('x" } UNION { ?s ?p ?o } #'), [])

    def test_price_keeps_amount_currency_and_offer_evidence(self):
        source = "Shop A lists Keyboard at 500 EUR; Shop B lists it at 600 USD."
        raw = Extraction.model_validate({"entities": [{"name": "Keyboard", "price": [
            {"value": "500.00", "unit": "EUR", "evidence": source},
            {"value": "600", "unit": "USD", "evidence": source}]}]})
        with patch.object(resolve_local, "search_matchName", return_value=[{"id": "Q1"}]) as search:
            result = resolve_local.resolve_extraction(raw)
        search.assert_called_once_with("Keyboard")
        prop = result.entities[0].properties["price"]
        self.assertEqual((prop.property_id, prop.value_type), ("P25", "Quantity"))
        self.assertEqual([c.value for c in prop.claims], [Decimal("500.00"), Decimal("600")])
        self.assertEqual([c.unit for c in prop.claims], ["EUR", "USD"])
        self.assertTrue(all(c.evidence == source and c.value_id is None for c in prop.claims))

    def test_resolves_subject_once_preserves_conflicts_and_source(self):
        original = extraction()
        before = original.model_dump()
        with patch.object(resolve_local, 'search_matchName', side_effect=[
            [{'id': 'Q1'}], [{'id': 'Q2'}]]) as search:
            result = resolve_local.resolve_extraction(original)
        self.assertEqual(search.call_args_list, [call('Yamaha P-150'), call('Yamaha')])
        entity = result.entities[0]
        self.assertEqual(entity.subject_id, 'Q1')
        self.assertEqual(entity.properties['width'].property_id, 'P2')
        self.assertEqual([c.value for c in entity.properties['width'].claims], [Decimal('999'), Decimal('1000')])
        self.assertTrue(all(c.unit == 'cm' and c.evidence == SOURCE for c in entity.properties['width'].claims))
        self.assertEqual(entity.properties['manufacturer'].claims[0].value_id, 'Q2')
        self.assertEqual(entity.properties['height'].claims, [])
        self.assertEqual(original.model_dump(), before)

    def test_ambiguous_candidates_retained_never_selected(self):
        with patch.object(resolve_local, 'search_matchName', return_value=[{'id': 'Q1'}, {'id': 'Q2'}]):
            entity = resolve_local.resolve_extraction(extraction()).entities[0]
        self.assertIsNone(entity.subject_id)
        self.assertEqual([c.id for c in entity.subject_candidates], ['Q1', 'Q2'])
        claim = entity.properties['manufacturer'].claims[0]
        self.assertIsNone(claim.value_id)
        self.assertEqual([c.id for c in claim.value_candidates], ['Q1', 'Q2'])
        self.assertTrue(claim.warnings)

    def test_value_lookup_failure_preserves_resolved_subject(self):
        with patch.object(resolve_local, 'search_matchName', side_effect=[
            [{'id': 'Q1'}], httpx.ConnectError('offline')]):
            entity = resolve_local.resolve_extraction(extraction()).entities[0]
        self.assertEqual(entity.subject_id, 'Q1')
        prop = entity.properties['manufacturer']
        self.assertEqual(prop.property_id, 'P6')
        self.assertEqual(prop.claims[0].value, 'Yamaha')
        self.assertTrue(prop.claims[0].warnings)

    def test_missing_names_do_not_discard_source(self):
        with patch.object(resolve_local, 'search_matchName', return_value=[]):
            entity = resolve_local.resolve_extraction(extraction()).entities[0]
        self.assertIsNone(entity.subject_id)
        self.assertTrue(entity.warnings)
        self.assertEqual(len(entity.properties['width'].claims), 2)

    def test_evidence_is_preserved_without_source_matching(self):
        with patch.object(resolve_local, 'search_matchName', return_value=[]) as search:
            result = resolve_local.resolve_extraction(extraction())
        self.assertTrue(search.called)
        self.assertEqual(result.entities[0].properties['width'].claims[0].evidence, SOURCE)

    def test_alias_records_are_not_merged_and_subject_lookups_are_cached(self):
        data = extraction()
        data.entities += [extraction('P150').entities[0], extraction().entities[0]]
        with patch.object(resolve_local, 'search_matchName', side_effect=lambda name: [
            {'id': 'Q2' if name == 'Yamaha' else 'Q1'}]) as search:
            result = resolve_local.resolve_extraction(data)
        self.assertEqual(len(result.entities), 3)
        self.assertEqual([e.name for e in result.entities], ['Yamaha P-150', 'P150', 'Yamaha P-150'])
        self.assertEqual(search.call_count, 3)


if __name__ == '__main__':
    unittest.main()
