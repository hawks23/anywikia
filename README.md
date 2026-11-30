# Anywikia

Anywikia turns text or a scanned document about musical keyboards into reviewed
facts in a local RDF knowledge graph.

**Start here:** [Run the program](how-to-run.md).

For understanding the program, read these in order:

1. [Workflow](workflow.md): the complete path from input to saved RDF.
2. [Backend guide](backend-guide.md): important functions, code examples and libraries.
3. [API reference](api-reference.md): each request, its input, output and purpose.
4. [Limitations](limitations.md): what the application does and does not support.

The HTTP entry point is `web_server.py`. All backend modules live in `functions/`.
The frontend is plain HTML, CSS and JavaScript in `frontend/`. There is no frontend
build step. Tests live in `tests/`; the application never imports them.

```text
PDF/image → /ocr → text
                    ↓
Typed text ────→ /extract → /match → human review → /changes → /export
```

`/changes` updates the running QLever graph and its persistent update log.
`/export` writes the complete graph to `keyboards-index/keyboards.nt`, builds a
fresh index, verifies it and switches the query server to that index.

This is a local, single-worker application. Source text and uploaded page images
are sent to the configured CampusAI service. The local RDF is queried through QLever.

The `modular` refactor removes the old dispatch/subprocess layers and preview API.
See [the cleanup record](documentation-checklist.md) for what changed.

## Input and review behavior

Type source text, or select/drop a PDF or image and click **Extract & match**.
Selecting a file queues it; processing starts only when you click the button.
The interface reports OCR, extraction and matching as separate stages.

Extraction preserves supported source claims and their evidence. Schema descriptions
include examples and explicit omission instructions: absent or unsupported values
stay empty, missing units stay null, and yes/no connection availability is not
turned into an invented numeric count. Polyphony number words must be returned
as numbers by the model; there is no local number-word conversion fallback.

The frontend maintains the review draft, compares values and collects confirmation.
The backend performs matching, independently validates selected changes, writes
RDF and verifies the result. Name matches and spelling suggestions still require
human review. Neither OCR nor extraction automatically saves facts.

## Validation

See [the run guide](how-to-run.md#tests) for Python and JavaScript test commands.
Tests use mocked external services and temporary data. Live CampusAI, Docker and
browser checks are separate from these offline tests. See the latest validation
notes in [the documentation checklist](documentation-checklist.md).