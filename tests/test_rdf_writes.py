"""Exercise real RDF construction and SPARQL updates offline, including retries."""

import uuid
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from rdflib import Graph, Literal, RDF, RDFS, SKOS, URIRef, XSD
from rdflib.compare import isomorphic

from functions.rdf.rdf_models import (
    APP,
    BASE,
    KB,
    WB,
    ClaimEdit,
    WriteRequest,
    validate_claim_value,
    property_catalog,
)
from functions.rdf.rdf_store import (
    RDFStore,
    add_statement_to_graph,
    build_reviewed_graph,
    property_uri,
    read_statement_records,
)


def fixture():
    graph = Graph()
    for spec in property_catalog():
        pid = spec["property_id"]
        graph.add((KB[pid], WB.propertyType, WB[spec["value_type"]]))
        for attr, kind in [
            ("directClaim", "direct/"),
            ("claim", ""),
            ("statementProperty", "statement/"),
            ("statementValue", "statement/value/"),
        ]:
            graph.add((KB[pid], WB[attr], property_uri(kind, pid)))
    # Price's offer relationship is deliberately not in the user property dropdown.
    graph.add((KB.P24, WB.directClaim, property_uri("direct/", "P24")))
    graph.add((KB.Q1, RDFS.label, Literal("Keyboard", lang="en")))
    graph.add((KB.Q2, RDFS.label, Literal("Maker", lang="en")))
    graph.add((KB.Q1, SKOS.altLabel, Literal("P150", lang="en")))
    return graph


def payload(**changes):
    return dict(
        mode="existing",
        target_id="Q1",
        name="Keyboard",
        confirmed=True,
        claims=[
            dict(property_id="P2", value="100", unit="cm", evidence="Width is 100 cm.")
        ],
        **changes
    )


class MemoryRuntime:
    endpoint = "in-memory test"

    def __init__(self, root, graph=None):
        self.root = Path(root)
        self.graph = fixture() if graph is None else graph
        self.updates = 0
        self.fail_after_write = False
        self.fail_before_write = False

    @contextmanager
    def exclusive(self):
        yield

    def assert_ready(self):
        pass

    def snapshot(self, endpoint=None):
        graph = Graph()
        for triple in self.graph:
            graph.add(triple)
        return graph

    def update(self, sparql):
        if self.fail_before_write:
            raise TimeoutError("offline")
        self.updates += 1
        self.graph.update(sparql)
        if self.fail_after_write:
            raise TimeoutError("response lost")

    def query(self, query):
        return json.loads(self.graph.query(query).serialize(format="json"))


class RDFWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runtime = MemoryRuntime(self.temp.name)
        self.store = RDFStore(self.runtime)

    def save(self, request):
        return self.store.save({**request, "request_id": uuid.uuid4().hex})

    def test_new_keyboard_and_new_color_get_distinct_automatic_ids(self):
        data = payload(request_id=uuid.uuid4().hex)
        data.update(mode="new", target_id=None, name="New keyboard")
        data["claims"].append(
            dict(
                property_id="P9",
                value="Maroon",
                create_value_entity=True,
                value_confirmed=True,
            )
        )
        result = self.store.save(data)
        self.assertEqual(result["entity_id"], "Q3")
        self.store.save(data)
        self.assertIn((KB.Q3, property_uri("direct/", "P9"), KB.Q4), self.runtime.graph)
        self.assertIn(
            (KB.Q4, RDFS.label, Literal("Maroon", lang="en")), self.runtime.graph
        )
        self.assertEqual(self.runtime.updates, 1)

    def test_new_value_rejects_existing_name_and_requires_confirmation(self):
        data = payload()
        data["claims"] = [
            dict(
                property_id="P6",
                value="Maker",
                create_value_entity=True,
                value_confirmed=True,
            )
        ]
        with self.assertRaisesRegex(ValueError, "already has a local entity"):
            self.save(data)
        data["claims"][0].update(value="New maker", value_confirmed=False)
        with self.assertRaisesRegex(ValueError, "explicitly confirm"):
            self.save(data)
        self.assertEqual(self.runtime.updates, 0)

    def test_missing_color_id_identifies_property_in_error(self):
        data = payload()
        data["claims"] = [dict(property_id="P9", value="Maroon")]
        with self.assertRaisesRegex(
            ValueError, "color: 'Maroon'.*keyboard ID is generated automatically"
        ):
            self.save(data)

    def test_add_persists_complete_quantity_and_verifies(self):
        result = self.save(payload())
        self.assertTrue(result["verified"])
        row = read_statement_records(self.runtime.graph, KB.Q1)[0]
        self.assertEqual(row["unit_uri"], "http://www.wikidata.org/entity/Q174728")
        self.assertIn(
            (KB.Q1, property_uri("direct/", "P2"), Literal("100", datatype=XSD.decimal)),
            self.runtime.graph,
        )
        self.assertEqual(len(self.store.inspect("Q1")["statements"]), 1)

    def test_explicit_confirmation_required(self):
        data = payload()
        data["confirmed"] = False
        with self.assertRaises(ValueError):
            self.save(data)
        self.assertEqual(self.runtime.updates, 0)

    def test_qlever_decimal_lexical_changes_verify_and_retry(self):
        snapshot = self.runtime.snapshot

        def qlever_snapshot(endpoint=None):
            graph = snapshot(endpoint)
            for subject, predicate_, value in list(graph):
                if (
                    isinstance(value, Literal)
                    and value.datatype == XSD.decimal
                    and "." not in str(value)
                ):
                    graph.remove((subject, predicate_, value))
                    graph.add(
                        (
                            subject,
                            predicate_,
                            Literal(str(value) + ".0", datatype=XSD.decimal),
                        )
                    )
            return graph

        self.runtime.snapshot = qlever_snapshot
        data = payload(request_id=uuid.uuid4().hex)
        self.assertTrue(self.store.save(data)["verified"])
        self.assertTrue(self.store.save(data)["verified"])
        self.assertEqual(self.runtime.updates, 1)

    def test_verification_excludes_semantically_reinserted_direct_values(self):
        data = payload()
        data["claims"][0]["value"] = "100.0"
        self.save(data)
        row = read_statement_records(self.runtime.graph, KB.Q1)[0]
        data["claims"][0].update(
            value="100",
            unit="mm",
            action="replace",
            statement=row["statement"],
            expected_version=row["version"],
        )
        self.assertTrue(self.save(data)["verified"])

    def test_inspection_includes_entity_value_labels(self):
        data = payload()
        data["claims"] = [
            dict(property_id="P6", value="Maker", value_id="Q2", value_confirmed=True)
        ]
        self.save(data)
        self.assertEqual(
            self.store.inspect("Q1")["statements"][0]["value_label"], "Maker"
        )

    def test_explicit_xsd_string_readback_is_equivalent(self):
        snapshot = self.runtime.snapshot

        def typed_snapshot(endpoint=None):
            graph = snapshot(endpoint)
            for s, p, o in list(graph):
                if isinstance(o, Literal) and o.datatype is None and not o.language:
                    graph.remove((s, p, o))
                    graph.add((s, p, Literal(str(o), datatype=XSD.string)))
            return graph

        self.runtime.snapshot = typed_snapshot
        self.assertTrue(self.save(payload())["verified"])

    def test_recorded_update_with_missing_metadata_reports_difference_without_reapplying(
        self,
    ):
        update = self.runtime.update

        def incomplete_update(sparql):
            update(sparql)
            self.runtime.graph.remove((None, APP.evidence, None))

        self.runtime.update = incomplete_update
        data = payload(request_id=uuid.uuid4().hex)
        result = self.store.save(data)
        self.assertEqual(result["status"], "applied_unverified")
        self.assertFalse(result["verified"])
        self.assertIn(str(APP.evidence), result["mismatched_predicates"])
        self.store.save(data)
        self.assertEqual(self.runtime.updates, 1)

    def test_equivalent_decimal_add_is_not_duplicated(self):
        self.save(payload())
        data = payload()
        data["claims"][0]["value"] = "100.00"
        self.save(data)
        self.assertEqual(len(read_statement_records(self.runtime.graph, KB.Q1)), 1)

    def test_ambiguous_quantity_cannot_be_replaced(self):
        self.save(payload())
        row = read_statement_records(self.runtime.graph, KB.Q1)[0]
        node = self.runtime.graph.value(
            URIRef(row["statement"]), property_uri("statement/value/", "P2")
        )
        self.runtime.graph.add(
            (node, WB.quantityUnit, URIRef("http://www.wikidata.org/entity/Q11573"))
        )
        data = payload()
        data["claims"][0].update(
            action="replace",
            statement=row["statement"],
            expected_version=row["version"],
        )
        with self.assertRaisesRegex(ValueError, "editable"):
            self.save(data)

    def test_entity_properties_reject_measurement_units(self):
        claim = ClaimEdit(
            property_id="P6",
            value="Maker",
            value_id="Q2",
            value_confirmed=True,
            unit="cm",
        )
        with self.assertRaisesRegex(ValueError, "does not take a unit"):
            validate_claim_value(claim, self.runtime.graph)

    def test_new_entity_and_price_linked_offer(self):
        data = payload()
        data.update(mode="new", target_id=None, name="New keyboard")
        data["claims"] += [
            dict(property_id="P25", value="500.00", unit="EUR", evidence="Shop offer")
        ]
        saved = self.save(data)
        target = KB[saved["entity_id"]]
        self.assertIn((target, RDF.type, APP.Keyboard), self.runtime.graph)
        offers = list(self.runtime.graph.subjects(property_uri("direct/", "P24"), target))
        self.assertEqual(len(offers), 1)
        self.assertFalse(
            list(self.runtime.graph.objects(target, property_uri("direct/", "P25")))
        )
        self.assertEqual(
            sum(
                r["property_id"] == "P25"
                for r in self.store.inspect(saved["entity_id"])["statements"]
            ),
            1,
        )

    def test_replace_one_statement_preserves_another(self):
        self.save(payload())
        data = payload()
        data["claims"][0]["value"] = "200"
        self.save(data)
        rows = read_statement_records(self.runtime.graph, KB.Q1)
        selected = next(r for r in rows if r["value"] == "100")
        data["claims"][0].update(
            action="replace",
            statement=selected["statement"],
            expected_version=selected["version"],
            value="150",
        )
        self.save(data)
        self.assertEqual(
            {r["value"] for r in read_statement_records(self.runtime.graph, KB.Q1)}, {"150", "200"}
        )
        self.assertEqual(
            {
                str(v)
                for v in self.runtime.graph.objects(KB.Q1, property_uri("direct/", "P2"))
            },
            {"150", "200"},
        )

    def test_replacement_cannot_target_other_entity_or_qualified_statement(self):
        self.save(payload())
        row = read_statement_records(self.runtime.graph, KB.Q1)[0]
        self.runtime.graph.add(
            (URIRef(row["statement"]), property_uri("qualifier/", "P26"), Literal("2026"))
        )
        data = payload()
        data["claims"][0].update(action="replace", statement=row["statement"])
        with self.assertRaisesRegex(ValueError, "editable"):
            self.save(data)

    def test_stale_statement_does_not_overwrite(self):
        self.save(payload())
        row = self.store.inspect("Q1")["statements"][0]
        self.runtime.graph.add((URIRef(row["statement"]), APP.note, Literal("changed")))
        data = payload()
        data["claims"][0].update(
            action="replace",
            statement=row["statement"],
            expected_version=row["version"],
            value="150",
        )
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(data)
        self.assertEqual(self.runtime.updates, 1)

    def test_unrelated_change_does_not_block_replacement(self):
        self.save(payload())
        row = self.store.inspect("Q1")["statements"][0]
        self.runtime.graph.add((KB.Q2, SKOS.altLabel, Literal("another name")))
        data = payload()
        data["claims"][0].update(
            action="replace",
            statement=row["statement"],
            expected_version=row["version"],
            value="150",
        )
        self.assertTrue(self.save(data)["verified"])

    def test_request_id_cannot_be_reused_for_different_changes(self):
        data = payload(request_id=uuid.uuid4().hex)
        self.store.save(data)
        data["claims"][0]["value"] = "999"
        with self.assertRaisesRegex(ValueError, "different changes"):
            self.store.save(data)

    def test_lost_response_and_duplicate_request_are_idempotent(self):
        data = payload(request_id=uuid.uuid4().hex)
        self.runtime.fail_after_write = True
        first = self.store.save(data)
        second = self.store.save(data)
        self.assertTrue(first["verified"] and second["verified"])
        self.assertEqual(self.runtime.updates, 1)

    def test_failure_before_update_can_retry_same_request(self):
        data = payload(request_id=uuid.uuid4().hex)
        self.runtime.fail_before_write = True
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.store.save(data)
        self.runtime.fail_before_write = False
        self.assertTrue(self.store.save(data)["verified"])

    def test_repeated_add_does_not_duplicate_statements(self):
        self.save(payload())
        self.save(payload())
        self.assertEqual(len(read_statement_records(self.runtime.graph, KB.Q1)), 1)

    def test_multiline_evidence_and_sparql_injection_remain_literals(self):
        text = 'Quoted "text"\n }; DELETE WHERE { ?s ?p ?o }; #'
        data = payload()
        data["source"] = text
        data["claims"][0]["evidence"] = text
        self.save(data)
        self.assertIn(
            (KB.Q2, RDFS.label, Literal("Maker", lang="en")), self.runtime.graph
        )
        self.assertTrue(list(self.runtime.graph.subjects(APP.evidence, Literal(text))))

    def test_duplicate_alias_creation_rejected(self):
        data = payload()
        data.update(mode="new", target_id=None, name="p150")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.save(data)

    def test_model_never_mutates_original_graph(self):
        before = self.runtime.snapshot()
        build_reviewed_graph(self.runtime.graph, WriteRequest.model_validate(payload()), "test")
        self.assertTrue(isomorphic(before, self.runtime.graph))

    def test_entity_value_requires_confirmed_existing_qid(self):
        data = payload()
        data["claims"] = [dict(property_id="P6", value="Maker", value_id="Q2")]
        with self.assertRaisesRegex(ValueError, "confirm"):
            self.save(data)
        data["claims"][0]["value_confirmed"] = True
        self.save(data)
        self.assertIn((KB.Q1, property_uri("direct/", "P6"), KB.Q2), self.runtime.graph)

    def test_unit_dimension_datatype_and_range_validation(self):
        for pid, value, unit in [
            ("P2", "10", "kg"),
            ("P7", "10", "cm"),
            ("P1", "1.5", None),
            ("P1", "-1", None),
            ("P2", "NaN", "mm"),
            ("P2", "0", "mm"),
            ("P25", "10", "JPY"),
            ("P16", "Infinity", "W"),
        ]:
            with self.subTest(pid=pid, value=value, unit=unit), self.assertRaises(
                ValueError
            ):
                validate_claim_value(
                    ClaimEdit(property_id=pid, value=value, unit=unit),
                    self.runtime.graph,
                )

    def test_url_and_external_id_validation(self):
        for pid, value in [
            ("P5", "javascript:alert(1)"),
            ("P17", "123"),
        ]:
            with self.subTest(pid=pid), self.assertRaises(ValueError):
                validate_claim_value(ClaimEdit(property_id=pid, value=value), self.runtime.graph)

    def test_counts_ignore_unit_text_and_use_dimensionless_unit(self):
        value, unit = validate_claim_value(
            ClaimEdit(property_id="P1", value="12", unit="kg"), self.runtime.graph
        )
        self.assertEqual(value, Literal("12", datatype=XSD.decimal))
        self.assertEqual(unit, URIRef("http://www.wikidata.org/entity/Q199"))

    def test_media_is_stored_as_reviewed_text(self):
        text = "https://example.org/image.png"
        value, unit = validate_claim_value(
            ClaimEdit(property_id="P18", value=text), self.runtime.graph
        )
        self.assertEqual(value, Literal(text))
        self.assertIsNone(unit)

    def test_quantity_conversion_uses_catalog_without_live_schema(self):
        value, unit = validate_claim_value(
            ClaimEdit(property_id="P2", value="1.25e2", unit="mm"), Graph()
        )
        self.assertEqual(value, Literal("125", datatype=XSD.decimal))
        self.assertEqual(unit, URIRef("http://www.wikidata.org/entity/Q174789"))

    def test_entity_read_rejects_injection(self):
        with self.assertRaises(ValueError):
            self.store.inspect("Q1 } DELETE WHERE {}")

    def test_server_restart_can_finish_uncertain_save(self):
        data = payload(request_id=uuid.uuid4().hex)
        self.runtime.fail_before_write = True
        with self.assertRaises(RuntimeError):
            self.store.save(data)
        self.runtime.fail_before_write = False
        self.assertTrue(RDFStore(self.runtime).save(data)["verified"])

    def test_uncertain_retry_rejects_changed_graph(self):
        data = payload(request_id=uuid.uuid4().hex)
        self.runtime.fail_before_write = True
        with self.assertRaises(RuntimeError):
            self.store.save(data)
        self.runtime.fail_before_write = False
        self.runtime.graph.add((KB.Q2, SKOS.altLabel, Literal("changed")))
        with self.assertRaisesRegex(ValueError, "graph changed"):
            self.store.save(data)
        self.assertEqual(self.runtime.updates, 0)


if __name__ == "__main__":
    unittest.main()
