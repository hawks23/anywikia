"""Exercise the public API with real RDF changes and mocked external services."""

import tempfile
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
import web_server
from functions.rdf import rdf_service
from functions.rdf.rdf_store import RDFStore
from tests.test_rdf_writes import MemoryRuntime, payload


class GraphHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = MemoryRuntime(directory.name)
        self.store = RDFStore(self.runtime)
        for name, value in [("runtime", self.runtime), ("store", self.store)]:
            patcher = patch.object(rdf_service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app = web_server.create_app()
        self.client = TestClient(self.app, base_url="http://localhost:8000")
        self.addCleanup(self.client.close)
        self.headers = {"X-Anywikia-CSRF": self.app.state.csrf_token}

    def post(self, path, body):
        return self.client.post(path, json=body, headers=self.headers)

    def test_extract_then_match_preserves_source_values(self):
        facts = {
            "entities": [
                {
                    "name": "Keyboard",
                    "width": [
                        {"value": "999", "unit": "cm", "evidence": "999 cm wide"}
                    ],
                }
            ]
        }
        with patch("web_server.extract_entities", return_value=facts) as extract:
            response = self.post("/extract", {"text": "Keyboard is 999 cm wide"})
        self.assertEqual(response.status_code, 200)
        extract.assert_called_once_with("Keyboard is 999 cm wide")
        with patch("functions.match.resolve_local.search_matchName", return_value=[{"id": "Q1"}]):
            matched = self.post("/match", response.json())
        self.assertEqual(matched.status_code, 200, matched.text)
        keyboard = matched.json()["entities"][0]
        self.assertEqual(keyboard["subject_id"], "Q1")
        self.assertEqual(keyboard["properties"]["width"]["claims"][0]["value"], "999")
        self.assertEqual(self.runtime.updates, 0)

    def test_save_read_replace_and_retry(self):
        body = payload(request_id=uuid.uuid4().hex)
        first = self.post("/changes", body)
        self.assertEqual(first.status_code, 200, first.text)
        record = self.client.get("/entities/Q1").json()
        row = record["statements"][0]
        body["request_id"] = uuid.uuid4().hex
        body["claims"][0].update(
            action="replace",
            statement=row["statement"],
            expected_version=row["version"],
            value="150",
        )
        saved = self.post("/changes", body)
        self.assertTrue(saved.json()["verified"])
        self.assertEqual(
            self.post("/changes", body).json()["status"], "already_applied"
        )
        self.assertEqual(self.runtime.updates, 2)
        self.assertEqual(
            self.client.get("/entities/Q1").json()["statements"][0]["value"], "150"
        )

    def test_status_search_and_export(self):
        status = self.client.get("/status").json()
        self.assertTrue(status["ready"])
        self.assertEqual(status["csrf"], self.app.state.csrf_token)
        self.assertTrue(status["properties"])
        self.assertEqual(
            self.client.get("/entities", params={"query": "Maker"}).json()["matches"],
            [{"id": "Q2", "name": "Maker"}],
        )
        with patch.object(
            rdf_service, "export_graph", return_value={"status": "running"}
        ) as export:
            self.assertEqual(
                self.post("/export", {"confirmed": True}).json()["status"], "running"
            )
        export.assert_called_once_with(True)

    def test_bad_confirmation_or_version_cannot_write(self):
        body = payload(request_id=uuid.uuid4().hex)
        for confirmed in [False, "true", 1]:
            body["confirmed"] = confirmed
            self.assertEqual(self.post("/changes", body).status_code, 400)
        self.assertEqual(self.runtime.updates, 0)
        body["confirmed"] = True
        self.post("/changes", body)
        row = self.client.get("/entities/Q1").json()["statements"][0]
        body["request_id"] = uuid.uuid4().hex
        body["claims"][0].update(action="replace", statement=row["statement"])
        self.assertEqual(self.post("/changes", body).status_code, 400)
        self.assertEqual(self.runtime.updates, 1)

    def test_access_checks(self):
        for headers in [
            {},
            {**self.headers, "Origin": "https://foreign.example"},
            {**self.headers, "Host": "foreign.example:8000"},
        ]:
            response = self.client.post(
                "/changes", json=payload(request_id=uuid.uuid4().hex), headers=headers
            )
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.runtime.updates, 0)

    def test_invalid_inputs_and_body_limit(self):
        with patch("web_server.extract_entities") as extract:
            for body in [
                {"text": ""},
                {"text": " "},
                {"text": "x" * 20001},
                {"text": "hello", "extra": 1},
            ]:
                self.assertEqual(self.post("/extract", body).status_code, 400)
            self.assertEqual(
                self.client.post("/extract", content="bad").status_code, 400
            )
            self.assertEqual(
                self.post("/extract", {"text": "x" * 500001}).status_code, 400
            )
            extract.assert_not_called()
        self.assertEqual(self.client.get("/entities/Q1%20bad").status_code, 400)

    def test_old_endpoints_and_private_files_are_absent(self):
        for path in [
            "/api/extract",
            "/api/graph/preview",
            "/.env",
            "/keyboards-index/keyboards.nt",
            "/handler.py",
        ]:
            self.assertEqual(self.client.get(path).status_code, 404)
        schema = self.client.get("/openapi.json").json()
        self.assertEqual(
            set(schema["paths"]),
            {
                "/ocr",
                "/extract",
                "/match",
                "/entities",
                "/entities/{qid}",
                "/changes",
                "/export",
                "/status",
            },
        )
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/docs").status_code, 200)


if __name__ == "__main__":
    unittest.main()
