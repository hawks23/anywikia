# Modular cleanup record

Implementation and documentation reconciled on 27 November 2026 in the WSL
checkout on branch `modular`.

## Implemented

- [x] Use `web_server.py` as the single HTTP entry point; keep modules in `functions/`.
- [x] Separate `/ocr`, `/extract` and `/match`.
- [x] Read comparison/replacement/saved values through `/entities/{qid}`.
- [x] Search entity-valued properties through `/entities?query=...`.
- [x] Save through one `/changes` request; remove preview expiry and separate confirm/verify routes.
- [x] Retain explicit confirmation, datatype/unit rules, precise replacement, statement versions,
  a single-writer lock, automatic QIDs, retry journals and read-back verification.
- [x] Export through `/export`; report readiness/job progress through `/status`.
- [x] Update all frontend callers, including uploads and safe retries after uncertain saves.
- [x] Preserve per-page OCR completion logs and the simple one-input OCR command.

## Removed or consolidated

| Previous file/feature | Replacement/reason |
| --- | --- |
| `web_app.py` | `web_server.py` |
| `handler.py` | Routes call named module functions directly |
| Root `api_http.py`, `api_models.py`, `local_rdf.py` | `functions/api_http.py`, `api_models.py`, `config.py` |
| `functions/web_review.py` | Direct extraction call; one entity inspection path |
| `functions/display_results.py` | Unused legacy CLI/flat-output presentation |
| `functions/progress.py` | Removed timer threads/quiet options; OCR page logs remain |
| `functions/qlever_checks.py` | Runtime readiness already supplied through `/status` |
| `functions/review_validation.py` | Actual write validation lives in `rdf_models.value_terms` |
| `functions/entity_catalog.py` | Small display-name helper belongs in `rdf_store.py` |
| `tests/start_qlever.py` | `python -m functions.setup_graph` |
| `test_QLeverUI.py` | `python -m functions.qlever_ui` |
| `extract_ids`, flat compatibility CLI and property-name lookup | Grouped entity resolution and fixed property mapping |
| Unused large schema example | Current examples in the API reference |
| Separate preview/confirm/verify endpoints and persisted preview expiry | One confirmed save and unified entity reads |
| Obsolete progress, flat-mapping, duplicate-validation and subprocess tests | Current domain/API tests cover retained behavior |
| `sd` | Accidental captured terminal/diff output |
| PDF `Zone.Identifier` artifact | Download metadata, not program data |
| `mermaid-diagram.png` | Editable current diagram in `workflow.md` |
| Python `qlever`/`requests` direct dependencies and unused dependency pins | Docker invokes QLever directly; HTTPX handles HTTP |

PyYAML is now an explicit direct dependency because the query UI imports it.
The lockfile retains installed/tested versions for the remaining dependency graph.

RDF/index files, `.anywikia` runtime/recovery data, credentials, proposal documents,
sample text, and the user's OCR image/PDF were preserved. Old runtime change
journals were not erased; the new API writes confirmed operations under `operations/`.

## Documentation reconciled

- [x] `README.md`: current entry point and reading order.
- [x] `workflow.md`: current endpoint diagram.
- [x] `how-to-run.md`: canonical WSL install/start/OCR/query-UI/test commands.
- [x] `backend-guide.md`: functions, libraries, Levenshtein example, RDF writes and export.
- [x] `api-reference.md`: all eight endpoints, request fields, responses and errors.
- [x] `limitations.md`: actual bounds and persistence/retry behavior.
- [x] Source docstrings and frontend labels: no obsolete preview instructions.

## Validation

- 97 Python tests passed: schema/extraction, matching, OCR, multipart uploads,
  API routing, RDF writes/retries, inspection and mocked export/recovery.
- Four offline JavaScript suites passed for comparison, review planning, input
  upload/drop flow and save/confirmation interactions.
- The app imports successfully and exposes exactly the eight intended API paths.
- Tests used Windows Python against the WSL source. WSL execution was unavailable
  to this session. Model calls and Docker operations were mocked; live RDF was not changed.
- A real-browser smoke check could not run because the browser permission gate
  declined access to the local fixture. The disposable fixture server was stopped.

For future changes, add concrete documentation tasks here. Before a requested
push, check this list against the final diff. This refactor itself does not perform
a live export, commit or push.

## Simplification reconciliation (30 November 2026)

- [x] Removed local polyphony conversion; retained the existing LLM instructions
  and numeric schema validation. Updated the model tests for numeric output and
  rejection of unconverted compounds.
- [x] Removed `validate_mapped_property()` and its drift-specific test. Resolution
  and write-catalog callers read datatypes through `property_definitions()`.
  Live graph schema and value validation remain.
- [x] Updated `backend-guide.md`, `api-reference.md` and `limitations.md` to
  describe the new behavior.
- [x] Reviewed `workflow.md`: endpoint flow is unchanged; no diagram edits needed.
- [x] Python syntax checks passed for changed source and tests.
- [ ] Run affected unit tests: the default Windows Python lacks dependencies;
  WSL execution is denied in this session.

## Deferred file processing and connection flags (30 November 2026)

- [x] Updated upload hint, `how-to-run.md`, `backend-guide.md` and
  `api-reference.md`: files wait for Extract & match; active stages are displayed.
- [x] Documented omission of presence-only connection claims without inventing counts.
- [x] Workflow endpoint sequence unchanged; no diagram change needed.
- [x] Input-handler JavaScript tests passed, including deferred picker/drop and stage messages.
- [x] 13 model/CampusAI-limit Python tests passed using the existing Miniconda Python,
  including numeric polyphony and presence-only connection regressions.
- [ ] Live CampusAI/browser verification remains for the user; no live graph writes performed.

## Extraction schema examples (30 November 2026)

- [x] Added source/expected-output examples to all 31 declared extraction schema
  fields (including shared claim fields and the top-level entities list).
- [x] Clarified presence versus counts, missing units, number words, identity,
  instrument/accessory distinctions and source-specific prices in descriptions.
- [x] `backend-guide.md`: explained that descriptions form part of the schema
  sent to CampusAI; examples guide output but do not guarantee accuracy.
- [x] 13 extraction-model and CampusAI-limit tests passed; strict SDK schema
  generation remains valid. No live model requests were made.
- [x] API payload shapes and workflow diagram unchanged.

## Explicit omission instructions (30 November 2026)

- [x] Extraction field descriptions explicitly require omission when the source
  lacks the required value type: empty property lists, no guessed defaults, and
  no invented names or evidence. Nullable units remain null when absent.
- [x] `backend-guide.md`: documented the explicit omission rule when reconciling
  extraction documentation before push. API shapes and diagrams are unchanged.

## Pre-push review (30 November 2026)

- [x] README updated with deferred file processing, frontend/backend responsibilities,
  extraction omission rules and links to validation instructions.
- [x] Backend guide now explicitly documents omission instructions; workflow diagram
  includes clicking Extract & match after choosing a file.
- [x] 13 extraction-model/CampusAI-limit tests passed with Miniconda Python.
- [x] Four offline JavaScript suites passed. Comparison and review-plan suites were
  run through an in-memory CommonJS wrapper to avoid Node's UNC package discovery
  failure; source-input and review-interaction suites ran normally.
- [x] Git diff whitespace check passed with CRLF line endings accounted for.
- [ ] Full Python suite: attempted, but eight modules could not import because the
  available Miniconda environment lacks rdflib and pdf2image. WSL execution denied.
- [ ] Live CampusAI/Docker/browser checks were not run.
- [ ] Commit and push remain pending: this chat grants read-only access to .git,
  and permission escalation is unavailable. Target is origin, branch modular.
  Include exported keyboards-index/keyboards.nt; keep .env and .anywikia ignored.

Suggested commit subject: Refactor backend workflow and improve reviewed extraction

Suggested body: Separate HTTP entry points and domain modules; retain verified,
retry-safe RDF writes and recoverable export. Defer file processing until explicit
submission, improve extraction schema examples and omission rules, reconcile the
README and backend/API guides, and include the reviewed RDF snapshot.