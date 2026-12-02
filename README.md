# Anywikia

A technical researcher building or maintaining a graph database has to deal with reading, reviewing and writing large amounts of data. This includes checking for latest data online and verifying whether the data is already  present in the database. This can be time consuming and difficult to memorize the queries. 

Anywikia is built to ease this process. As a proof of concept, Anywikia works with keyboards wikibase, but could be extended to other use-cases such as medicines as well. 

It reads a passage about a musical keyboard, extracts facts with supporting evidence, and lets a reviewer choose which facts to save in a local RDF graph. For example, from *"The Yamaha P-150 is 1385 mm wide"*, the program can extract the keyboard's name, the width of 1385, the unit mm, and the sentence as evidence. It looks up the local keyboards RDF for existing data regarding Yamaha P-150 Keyboard. If that data exists, it allows the user to modify that data and replace it with the new reading. The program automatically verifies that the data is in the right data-type and whether the units are correct. In case Yamaha P-150 keyboard entity does not exist in the RDF, then it allows the user to create and add it as a new keyboard, allocating the next available Entity ID (QID) to the new entity.

The feature-set becomes more useful when the user sees a product description brochure about the keyboard. The app allows the user to upload a PDF or Image of the brochure and perform the same activity.

## Program Flowchart

![Keyboard facts flow from OCR or typed text through matching, review and saving to QLever, with an optional export and index rebuild.](program-flow.png)

[web_server.py](web_server.py) connects each HTTP route to its Python function, providing FastAPI endpoints. The browser holds and maintains the draft while the reviewer confirms an existing or new keyboard, checks units and selects claims. 

## Important functions

| Where to read | What the code does |
|---|---|
| [OCR](functions/extract/ocr.py) | `transcribe_document` opens an image or converts a PDF into page images. It calls `transcribe_image` for each page and returns the text in reading order. |
| [Extraction](functions/extract/extract_input.py) | `extract_entities` prepares the passage and instructions. `structured_completion` requests a CampusAI response using the [extraction models](functions/extract/pydantic_models.py). These define the keyboard properties and the fields for each claim. The descriptions distinguish product features from supported facts: for example, "88 keys" supplies a key count, while "GHS Matte Black Keys" describes the action and finish. |
| [Exact matching](functions/match/resolve_local.py) | `resolve_extraction` uses `search_matchName` to look up local labels and aliases. The [result models](functions/match/resolved_models.py) keep matches, candidates and warnings alongside the source facts. |
| [Name suggestions](functions/match/similar_names.py) | `suggest_names` compares a name with cached local names using edit distance. `add_name_suggestions` attaches candidates so the reviewer can choose. |
| [Graph reads](functions/rdf/rdf_read.py) | `search_entities` finds candidates by name, alias or ID. `inspect_entity` retrieves stored facts. `read_statement_records` turns those facts into rows with values, units and, where available, a statement ID and version for replacement. |
| [Value rules](functions/rdf/rdf_models.py) | `validate_claim_value` chooses the rules for the property's type. For the width example it turns the reviewed number into an RDF decimal and mm into a unit identifier. |
| [Graph edits](functions/rdf/rdf_edit.py) | `build_reviewed_graph` copies the graph, selects or creates the keyboard and processes the selected claims. `validate_replacement` checks the version of a statement being replaced. `add_statement_to_graph` adds the fact, its evidence and its unit to the copy. A price belongs to an offer linked to the keyboard. |
| [Saving](functions/rdf/rdf_store.py) | `RDFStore.save` holds the writer lock while it reads, prepares and applies an edit. `load_or_prepare_operation` records the exact additions and deletions under a request ID. `apply_and_verify_operation` sends them to QLever and reads back the result. A retry uses the same ID so a lost response cannot create a second keyboard. |
| [Verification](functions/rdf/rdf_verification.py) | `operation_was_applied` looks for the save's marker. `verification_report` checks that the additions are present and the deletions are gone. |
| [Graph service](functions/rdf/rdf_service.py) | `export_graph` starts one background export. `run_export_job` runs the rebuild, and `status` supplies readiness and progress to the browser. |
| [Database runtime](functions/qlever/qlever_runtime.py) | `initialize` starts or recovers the saved database. `snapshot` reads triples into Python and `update` sends a SPARQL write. `rebuild` exports the graph, verifies a new index and keeps the previous one available for recovery. |
| [HTTP handling](functions/api/api_http.py) | `LocalRequestMiddleware` checks local requests, upload sizes and action tokens. `install_error_handlers` returns readable errors. The [request models](functions/api/api_models.py) describe what each endpoint accepts. |

An **RDF triple** has a subject, a property and a value. One reviewed fact can require several triples to preserve the value, unit and evidence. In the save code, `proposed_triples - current_triples` gives the triples to insert. Reversing the subtraction gives the triples to delete.

## Run with Docker

Open an Ubuntu terminal in the project folder (`cd ~/anywikia` for this checkout). Run `docker info` and `docker compose version`. If Docker cannot connect, start Docker Engine or Docker Desktop. In WSL, enable Docker Desktop integration for your Ubuntu distribution and retry the checks in that terminal.

1. **Configure CampusAI once.** Run `cp -n .env.example .env`, open `.env`, and enter your `CAMPUSAI_API_KEY`. Connect to the CampusAI VPN before using OCR or extraction.
2. **Start the app in the foreground on the first run.** Run `bash docker.sh up --build api`. Docker builds the Python API image. The API starts a separate QLever container and builds or resumes the keyboard index. **Leave this terminal open** and wait for `Uvicorn running` on port 8000. If the command exits early, the last lines show which step failed.
3. **Check the app.** In your browser, open [keyboard Q1](http://127.0.0.1:8000/entities/Q1). Look for `Yamaha P-150` in the response. This checks both the API and the graph. Then open [Anywikia](http://127.0.0.1:8000) to use the app.

**Running in the background.** On subsequent starts, run `bash docker.sh`. Use `bash docker.sh logs -f api` to watch startup. Ctrl-C leaves this log view while the background service continues. With the foreground command in step 2, Ctrl-C stops the service.

**If you see `service "api" is not running`.** The `exec` command needs a running API container. From the project folder, run `bash docker.sh ps -a`. If the API shows `Exited`, read its last messages with `bash docker.sh logs --tail 50 api`. If the API is absent or stopped, use the foreground command in step 2. Wait for Uvicorn before retrying. To check Q1 from inside the container, open a **second Ubuntu terminal** in the project folder and run:

```bash
bash docker.sh exec -T api python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/entities/Q1').raise_for_status().json()['name'])"
```

**Stop or resume.** Run `bash docker.sh down` to stop and remove the API container. QLever runs separately and keeps its data. Run `bash docker.sh` to start the API again. This setup uses the host network and Docker socket and is intended for a trusted local machine.

## API endpoints

Start the API using one of the run guides and wait for Uvicorn. For routes marked **token**, get the `csrf` value from `GET /status` and send it in the `X-Anywikia-CSRF` header. POST requests use JSON except for the upload.

| Method and path | Input | Result |
|---|---|---|
| POST `/ocr` (token) | Multipart field `file`: PDF, PNG, JPEG or WebP, up to 20 MiB | Object containing transcribed `text` |
| POST `/extract` | `text`, up to 20,000 characters | `entities` containing named keyboards and extracted claims |
| POST `/match` | Extraction result | Keyboards with matching IDs, suggestions and warnings |
| GET `/entities?query=...` | Name, alias or ID | Matching IDs and names in `matches` |
| GET `/entities/{qid}` | Local ID such as `Q1` | Name, ID and stored statements |
| POST `/changes` (token) | Confirmed keyboard, selected claims and a 32-character lowercase hexadecimal request ID | Save status, entity ID, summary and verification. Retry with the same ID and body after a lost response. |
| POST `/export` (token) | `{"confirmed":true}` | Background job status. Poll `/status` for completion. |
| GET `/status` | No body | Readiness, graph endpoint, properties, export progress and CSRF token |

With the server running, run this example in a second terminal with curl installed. This endpoint calls CampusAI, so it requires the configured API key and VPN connection.

```bash
curl -sS http://127.0.0.1:8000/extract -H 'Content-Type: application/json' -d '{"text":"The carrying case has a padded handle."}'
```

Expected response: `{"entities":[]}`. A passage describing a supported keyboard can return its name and lists of claims with their evidence. See [interactive request schemas](http://127.0.0.1:8000/docs) for complete payloads.

## Dataset

We use the musical keyboard dataset created and maintained by Finn Aarup Nielsen on the [Keyboards Wikibase](https://keyboards.wikibase.cloud/wiki/Main_Page). Anywikia queries a bundled [RDF snapshot in N-Triples format](keyboards-index/keyboards.nt). The counts below describe that snapshot.

The **keyboard model is the top-level entity in our workflow**. We start with a model and follow its properties outward. For example, start at **Yamaha P-150 (Q1)** and follow **manufacturer (P6)** to **Yamaha (Q2)**. Yamaha is another item with its own properties. Following **width (P2)** from the same keyboard gives the decimal value **1385.0**. When reviewing the sentence *“The Yamaha P-150 is 1385 mm wide"*, the application can store the amount, unit and supporting sentence together.

The snapshot contains **7,380 distinct RDF triples**, **93 items with local Q identifiers**, and **32 distinct local P identifiers**. The items include manufacturers, sellers and saved queries as well as keyboards. In particular, 34 items explicitly link to **keyboard model (Q14)** through **instance of (P11)**. Of the 32 P identifiers, **30 have property definitions** in the [catalog](property_list.json). P28 and P32 appear only with timestamps.

Each Wikibase property declares the kind of value it accepts. The 30 defined properties use eight datatypes:

| Wikibase datatype | Properties | Meaning and example |
|---|---:|---|
| `Quantity` | 17 | A numeric amount, with a unit where applicable. Examples include key count (P1), width (P2) and price (P25). |
| `WikibaseItem` | 6 | A link to another item, such as a manufacturer (P6) or seller (P23). |
| `ExternalId` | 2 | An identifier in another system, such as a Wikidata item ID (P17). |
| `Url` | 1 | A web address (P5). |
| `Time` | 1 | A date or time value (P26). |
| `Monolingualtext` | 1 | Text paired with its language, such as a question (P27). |
| `CommonsMedia` | 1 | A Wikimedia Commons media filename, used for an image (P18). |
| `String` | 1 | Plain text, used for a URL format (P30). |

In RDF, the items and properties have URIs. Literal values in this file include decimals, integers, date-times, plain strings and language-tagged text such as `"Yamaha"@en`. The property's Wikibase datatype tells the application how to interpret that value.

The original snapshot date and redistribution license are unverified. Individual entity timestamps describe those entities. Confirm redistribution terms with the source owner before publishing the dataset.

## Run the Python service locally with uv

Use this route to run the API directly in Ubuntu. Run the commands from the project folder with uv installed (`uv --version`), Docker available (`docker info`), and the CampusAI `.env` configured as above. If the Docker API is already running on port 8000, stop it with `bash docker.sh down` before starting the local API. For PDF input, install Poppler with `sudo apt install poppler-utils`.

```bash
uv sync --locked
uv run python -m functions.qlever.setup_graph
uv run python web_server.py
```

Wait for graph setup to finish before starting the web server. Leave the server terminal open, then open [Anywikia](http://127.0.0.1:8000). Ctrl-C stops the local server.

`uv sync` creates the project's Python 3.12 virtual environment from `pyproject.toml` and `uv.lock`. To import dependencies from the project's `requirements.txt`, run `uv add -r requirements.txt`. This updates the project metadata, lockfile and virtual environment. Docker installs the same locked versions.

## Evaluation and results

| Check | Result |
|---|---|
| Automated Python tests | All 105 tests passed in a fresh uv environment. The suite covers extraction schemas, entity matching, HTTP requests, RDF saves and retries, and index recovery. External services are simulated in these tests. |
| Browser logic tests | All four JavaScript test scripts passed. They exercise source input, claim comparison, review planning and user interactions. |
| Live CampusAI extraction | Given *“The Yamaha P-150 is 1385 mm wide.”*, the model returned the keyboard name `Yamaha P-150`, width `1385`, unit `mm`, and the input sentence as evidence. |
| Manual PDF OCR | We tested document transcription using the [Yamaha YDP-V240 OCR test PDF](examples/YDP-V240-ocr-test.pdf). |
| Manual deployment | We verified that the application runs with Docker on Linux. |

To repeat the PDF check, start the app, select the linked PDF and click **Extract & match**. Compare the OCR text with the brochure, then check whether the extracted claims have the right values, units and supporting text. Checking transcription and extraction separately helps identify where a discrepancy first appears.

The automated tests check program behavior. The passage and brochure provide qualitative examples. We did not measure an overall OCR or extraction accuracy rate.

## Test locally

From the project folder, run `uv sync --locked` for the Python suite. The four JavaScript checks also require Node.js (`node --version`). These offline tests use fixtures and can run with the app stopped and the VPN disconnected.

```bash
uv run python -m unittest discover -s tests
node tests/test_comparison.cjs
node tests/test_review_plan.cjs
node tests/test_source_input.cjs
node tests/test_review_interactions.cjs
```

## Use of generative AI

I used OpenAI Codex during development to help organize the Python modules, create the front-end and configure Docker and uv. AI was also used in the backend code which help maintain the working copy of the RDF draft that the user edits. It was used in helping with documentation and evaluation summary.

The application itself uses CampusAI to transcribe document images and extract structured claims from text. Each extracted claim includes supporting text so a reviewer can check it before saving it to the knowledge graph.