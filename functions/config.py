"""Shared paths and endpoint for the local Keyboards snapshot."""

import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("ANYWIKIA_DATA_DIR", PROJECT_DIR))
INDEX_DIR = DATA_DIR / "keyboards-index"
RDF_PATH = INDEX_DIR / "keyboards.nt"
# QLever serves the writable keyboard graph on this local endpoint.
SPARQL_ENDPOINT = "http://127.0.0.1:7072"
RUNTIME_DIR = DATA_DIR / ".anywikia"
