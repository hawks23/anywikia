# Run Anywikia

Use the WSL checkout and run commands in Ubuntu:

```bash
cd ~/anywikia
source .venv/bin/activate
```

## Install dependencies

If this environment was created with uv and has no pip, install through uv:

```bash
uv pip install --python .venv/bin/python -r requirements.lock.txt
```

If pip is already available, use:

```bash
python -m pip install -r requirements.lock.txt
```

For a fresh environment with uv:

```bash
uv venv .venv
source .venv/bin/activate
uv pip install --python .venv/bin/python -r requirements.lock.txt
```

PDF conversion needs the Ubuntu Poppler programs `pdfinfo` and `pdftoppm`:

```bash
sudo apt update
sudo apt install poppler-utils
```

`pdf2image` is a Python wrapper around these programs. Installing its Python
package alone does not install Poppler.

Start Docker Desktop and enable integration for Ubuntu-22.04. Check in WSL:

```bash
docker info
```

The Python `qlever` package is no longer required. This application runs the
QLever server and index builder inside Docker directly.

## Configure CampusAI

Keep your existing `.env`. For a fresh checkout, copy `.env.example` to `.env`
and fill in:

```dotenv
CAMPUSAI_API_KEY=your-key
CAMPUSAI_MODEL=chat
CAMPUSAI_API_URL=https://api.campusai.compute.dtu.dk/v1
LLM_TIMEOUT=180
LLM_MAX_TOKENS=8192
CAMPUSAI_OCR_MODEL=
```

`CAMPUSAI_MODEL` must support structured Chat Completions. OCR needs an
image-capable model: set `CAMPUSAI_OCR_MODEL` if a different model is needed.
An empty OCR model setting uses `CAMPUSAI_MODEL`. The timeout and output-token
limit apply to each model request. Requests are not retried automatically.

Do not commit `.env` or `.anywikia/`; both are ignored.

## Start the graph and web server

```bash
python -m functions.setup_graph
python web_server.py
```

Setup creates or resumes the managed graph; it preserves existing updates.
The first run downloads the QLever Docker image and builds an index. Later runs
resume the saved index. Run setup again to recover an interrupted export.

Open [Anywikia](http://127.0.0.1:8000).
Interactive API documentation is at [Swagger UI](http://127.0.0.1:8000/docs).
Use one server worker; the cache and export-job state belong to this process.

In the browser:

1. Paste text, choose a file, or drop one PDF/image into the upload box.
   File selection does not start a request. Click **Extract & match** to run OCR
   for the selected file, then extraction and matching automatically. The page
   displays the active stage and elapsed time.
2. Review extracted facts and exact/fuzzy name candidates.
3. Confirm an existing keyboard or confirm that it is a new entity.
4. Select the values to save, check units and confirm entity-valued fields.
5. Apply the changes and read the save verification result.
6. Export/rebuild when you want `keyboards.nt` to contain the live changes.

## OCR from the terminal

Each command takes one required input path:

```bash
python functions/ocr.py functions/image.png
```

```bash
python functions/ocr.py functions/YDP-V240_Final_sized.pdf
```

For PDFs, pages are converted to images and transcribed in order. The terminal
prints `OCR complete on page N of TOTAL` after each successful page. The final
text has `Page 1`, `Page 2`, and so on. Numbering restarts for each input.
There are no page-selection, quiet or rendering-options flags.

## Optional QLever query editor

```bash
python -m functions.qlever_ui
```

Open [QLever UI](http://127.0.0.1:8178). It queries the same managed graph on port
7072. It is a separate query interface, not where the browser review draft lives.

## Tests

From the project root:

```bash
python -m unittest discover -s tests
node tests/test_comparison.cjs
node tests/test_review_plan.cjs
node tests/test_source_input.cjs
node tests/test_review_interactions.cjs
```

Python tests use fake model responses and temporary RDF graphs. Docker lifecycle
commands are mocked. PDF rendering is tested with Poppler when installed. No test
changes your live RDF or spends CampusAI tokens. The JavaScript tests exercise
comparison, review planning and browser event handlers without a browser.

An optional real-browser smoke test uses `python -m tests.browser_fixture` and
`node tests/browser_smoke.cjs`, with Playwright installed in your test environment.
That fixture uses temporary in-memory RDF, not your saved graph.

## Common failures

- **No module named pip:** use the uv command above.
- **PDFInfoNotInstalledError:** install `poppler-utils` in the same Ubuntu environment.
- **Graph not initialized/stopped:** check Docker, then run `python -m functions.setup_graph`.
- **Statement changed:** reload its current values, review them, and save again.
- **Update status uncertain:** use “Check previous update”; it retries the same request.
- **OCR text above 20,000 characters:** the full text remains in the input box.
  Shorten it before extraction; the application does not silently truncate it.
- **Interrupted rebuild:** run setup to recover the previous graph before editing.

The old `web_app.py`, `handler.py`, `tests/start_qlever.py` and `test_QLeverUI.py`
commands have been removed. Use the commands on this page.
