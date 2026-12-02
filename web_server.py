"""Anywikia's HTTP entry point: python web_server.py.

Each route calls a named function in functions/. Read README.md for the
pipeline and open /docs for request formats. The server does not
start Docker automatically; run python -m functions.qlever.setup_graph first.
"""

from pathlib import Path
import secrets
import shutil
import tempfile

from fastapi import FastAPI, Request, Security, UploadFile, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader
import uvicorn

from functions.api.api_http import (
    LocalRequestMiddleware,
    install_error_handlers,
    MAX_UPLOAD_BYTES,
)
from functions.api.api_models import (
    ChangeRequest,
    ErrorResponse,
    ExtractionRequest,
    ExportRequest,
)
from functions.extract.extract_input import extract_entities
from functions.extract.pydantic_models import Extraction
from functions.match.resolve_local import resolve_extraction
from functions.match.similar_names import add_name_suggestions, invalidate_name_cache
from functions.rdf import rdf_service

ROOT = Path(__file__).resolve().parent
csrf_header = APIKeyHeader(
    name="X-Anywikia-CSRF",
    auto_error=False,
    description="Copy csrf from GET /status. Required for OCR, saving and exporting.",
)


def create_app():
    """Create routes without network calls. Blocking work runs in FastAPI's thread pool."""
    application = FastAPI(
        title="Anywikia",
        version="2.0.0",
        description="OCR → extract → match → review → save → export.",
        responses={
            "default": {
                "model": ErrorResponse,
                "description": "Application error with a readable message.",
            }
        },
    )
    application.state.csrf_token = secrets.token_urlsafe(32)
    application.add_middleware(
        LocalRequestMiddleware, csrf_token=application.state.csrf_token
    )
    install_error_handlers(application)

    @application.post("/extract", tags=["Input"])
    def extract_endpoint(body: ExtractionRequest):
        """Send text to CampusAI and return typed facts. Does not query or change RDF."""
        return extract_entities(body.text)

    @application.post("/match", tags=["Review"])
    def match_endpoint(body: Extraction):
        """Resolve exact labels/aliases in QLever, then suggest similar keyboard names.

        Suggestions use Levenshtein distance below 3 and never confirm an identity.
        All extracted values and evidence remain available for human review.
        """
        resolved = resolve_extraction(body)
        return add_name_suggestions(resolved.model_dump(mode="json"))

    @application.post("/ocr", tags=["Extraction"], dependencies=[Security(csrf_header)])
    def ocr_endpoint(file: UploadFile) -> dict[str, str]:
        """Transcribe one uploaded PDF/image and return {text}; does not write RDF.

        The browser sends the transcribed text to /extract. The terminal OCR
        command uses the same transcribe_document function.
        """
        from functions.extract.ocr import transcribe_document
        from openai import OpenAIError, APITimeoutError
        from pdf2image.exceptions import (
            PDFInfoNotInstalledError,
            PDFPageCountError,
            PDFSyntaxError,
        )
        from PIL import UnidentifiedImageError

        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".pdf", ".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError("Upload a PDF, PNG, JPEG or WebP file.")
        if not file.size or file.size > MAX_UPLOAD_BYTES:
            raise ValueError("Upload one nonempty file up to 20 MB.")
        # A fixed temporary filename avoids using user-supplied paths on disk.
        with tempfile.TemporaryDirectory(prefix="anywikia-upload-") as directory:
            path = Path(directory) / ("source" + suffix)
            with path.open("wb") as target:
                shutil.copyfileobj(file.file, target)
            try:
                return {"text": transcribe_document(path)}
            except PDFInfoNotInstalledError as error:
                raise HTTPException(
                    503, "PDF OCR needs Poppler: sudo apt install poppler-utils"
                ) from error
            except (PDFPageCountError, PDFSyntaxError, UnidentifiedImageError) as error:
                raise HTTPException(
                    400,
                    "Cannot read this file. Upload a valid image or an unprotected PDF.",
                ) from error
            except APITimeoutError as error:
                raise HTTPException(
                    504,
                    "CampusAI OCR timed out. Check the service and network connection.",
                ) from error
            except OpenAIError as error:
                raise HTTPException(
                    502,
                    "CampusAI OCR failed. Check your API configuration and that the model supports images.",
                ) from error

    @application.get("/entities", tags=["Review"])
    def search_endpoint(query: str = Query(min_length=1, max_length=250)):
        """Search local names/aliases or a QID for entity-valued properties such as maker."""
        return {"matches": rdf_service.store.search(query)}

    @application.get("/entities/{qid}", tags=["Review"])
    def entity_endpoint(qid: str):
        """Read names, stored values and statement versions for comparison or replacement."""
        return rdf_service.store.inspect(qid)

    @application.post("/changes", tags=["Saving"], dependencies=[Security(csrf_header)])
    def changes_endpoint(body: ChangeRequest):
        """Validate, apply and verify one confirmed update or new entity.

        Repeat exactly the same request_id and body after a lost response. A stored
        operation marker prevents a second entity or a duplicate application.
        """
        result = rdf_service.store.save(body.model_dump())
        invalidate_name_cache()
        return result

    @application.post("/export", tags=["Saving"], dependencies=[Security(csrf_header)])
    def export_endpoint(body: ExportRequest):
        """Export the live graph, build and verify a fresh index, then switch to it.

        Returns immediately; GET /status reports progress. The old RDF and index
        remain as backups. Live saves are blocked during this operation.
        """
        return rdf_service.export_graph(body.confirmed)

    @application.get("/status", tags=["Status"])
    def status_endpoint(request: Request):
        """Return readiness, editable properties, export progress and the browser token."""
        return {**rdf_service.status(), "csrf": request.app.state.csrf_token}

    # Explicit asset allowlist: never expose .env, runtime files or repository RDF.
    @application.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "frontend" / "index.html", media_type="text/html")

    def add_asset_route(name, media_type):
        def asset():
            return FileResponse(ROOT / "frontend" / name, media_type=media_type)

        application.add_api_route(
            "/" + name, asset, methods=["GET"], include_in_schema=False
        )

    for name in ("app.js", "comparison.js", "review-plan.js", "rdf-review.js"):
        add_asset_route(name, "text/javascript")
    add_asset_route("style.css", "text/css")
    return application


app = create_app()

if __name__ == "__main__":
    # A single worker owns the name cache and export job. Local access only.
    uvicorn.run(app, host="127.0.0.1", port=8000, workers=1, proxy_headers=False)
