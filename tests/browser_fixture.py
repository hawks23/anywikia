"""Disposable browser fixture: real HTTP/write logic with an in-memory RDF backend.

No Docker, CampusAI or repository RDF is modified. For manual/automated UI smoke
testing run `python -m tests.browser_fixture`, then open port 8012.
"""

import tempfile
import uvicorn

import web_server
from functions.rdf import rdf_service
from functions.rdf.rdf_models import property_catalog, KB, UNIT_BASE
from functions.rdf.rdf_store import RDFStore, add_statement_to_graph, property_uri
from rdflib import Literal, URIRef, XSD
from tests.test_rdf_writes import MemoryRuntime


def main():
    with tempfile.TemporaryDirectory() as directory:
        runtime = MemoryRuntime(directory)
        add_statement_to_graph(
            runtime.graph,
            KB.Q1,
            "P2",
            Literal("80", datatype=XSD.decimal),
            URIRef(UNIT_BASE + "Q174728"),
            "old width",
            URIRef("urn:fixture"),
            "fixture",
            False,
        )
        rdf_service.runtime = runtime
        rdf_service.store = RDFStore(runtime)
        rdf_service.status = lambda: {
            "ready": True,
            "message": "",
            "properties": property_catalog(),
            "rebuild": None,
            "endpoint": "in-memory test",
        }
        web_server.extract_entities = lambda text: {
            "entities": [
                {
                    "name": "Keyboard",
                    "keys": [{"value": "61", "unit": None, "evidence": "Fixture"}],
                    "width": [{"value": "81", "unit": "cm", "evidence": "Fixture"}],
                    "manufacturer": [{"value": "Maker", "evidence": "Fixture"}],
                },
                {
                    "name": "Test Synth",
                    "keys": [{"value": "73", "unit": None, "evidence": "Fixture"}],
                },
            ]
        }
        from functions.match import resolve_local

        resolve_local.search_matchName = lambda name: (
            [{"id": "Q1"}]
            if name == "Keyboard"
            else [{"id": "Q2"}] if name == "Maker" else []
        )
        web_server.add_name_suggestions = lambda result: result
        print("Disposable browser fixture http://127.0.0.1:8012", flush=True)
        uvicorn.run(
            web_server.create_app(),
            host="127.0.0.1",
            port=8012,
            workers=1,
            proxy_headers=False,
        )


if __name__ == "__main__":
    main()
