# Understanding the backend

Read `web_server.py` first. Each route names the function that does its work.
There is no dispatcher or extraction subprocess. The main pipeline is:

```text
OCR (optional) → extract facts → match names → review → save → export
```

The browser starts each API request. Backend functions call Python functions
directly; they do not make HTTP calls back into their own FastAPI server.

## 1. Files and libraries

| File | Responsibility |
| --- | --- |
| `web_server.py` | FastAPI routes, uploads, frontend files, Uvicorn startup |
| `functions/ocr.py` | Load PDF/images, transcribe each page, join numbered text |
| `functions/extract_input.py` | Extraction prompt and structured CampusAI request |
| `functions/pydantic_models.py` | Source fact schemas and property mapping |
| `functions/resolve_local.py` | Exact label/alias lookup and grouped ID resolution |
| `functions/resolved_models.py` | Matching result schemas, candidates and warnings |
| `functions/similar_names.py` | Levenshtein distance, name cache and suggestions |
| `functions/rdf_models.py` | Save schemas, units and RDF datatype validation |
| `functions/rdf_store.py` | Read records, build changes, allocate IDs, save and verify |
| `functions/rdf_service.py` | Graph status and export background job |
| `functions/qlever_runtime.py` | QLever HTTP/Docker calls, locking, index switching/recovery |
| `functions/config.py` | Project/RDF/runtime paths and QLever endpoint |
| `functions/api_models.py` | Small HTTP request/error schemas |
| `functions/api_http.py` | Local access, body limits and readable HTTP errors |
| `functions/setup_graph.py` | Explicit graph setup/recovery command |
| `functions/qlever_ui.py` | Optional Docker query editor |

`property_list.json` is the property catalog. `keyboards-index/keyboards.nt` is
the exported RDF source. `.anywikia/` contains the live index and recovery data.

| Library/tool | Purpose |
| --- | --- |
| FastAPI / Uvicorn | Route requests, generate `/docs`, serve localhost:8000 |
| Pydantic | Validate JSON and describe structured extraction |
| OpenAI Python SDK | Call CampusAI's compatible Chat Completions API |
| python-dotenv | Load `.env` model/key settings |
| pdf2image / Poppler | Convert PDF pages to images |
| Pillow | Open images and encode PNG bytes |
| python-multipart | Parse uploaded files |
| HTTPX | Send QLever queries/updates and configure SDK timeouts |
| RDFLib | Represent/serialize RDF triples and compare graphs |
| Docker / QLever | Run the graph server and index builder |
| PyYAML | Configure the optional QLever query UI |

Python's standard library supplies JSON, temporary files, base64, Decimal,
UUIDs, locks and the export thread. There is no vector database, ORM or task queue.
Direct dependencies are in `requirements.txt`; retained versions are pinned in
`requirements.lock.txt`.

## 2. OCR: file to text

`POST /ocr` temporarily saves the upload and calls `transcribe_document`.
The essential loop is:

```python
pages = convert_from_path(path)  # PDF: one Pillow image per page
for page_number, image in enumerate(pages, start=1):
    text = transcribe_image(client, model, image)
    results.append(f"Page {page_number}\n\n{text}")
return "\n\n".join(results)
```

An image input becomes a one-element list. `transcribe_image` encodes PNG bytes
as base64, places them in an `image_url` message and calls
`client.chat.completions.create`. Its response is plain transcription text.
The long constant in `ocr.py` is the transcription prompt, not control flow;
it instructs the model to preserve wording, tables, values and units.

The terminal logs each page's start and successful completion. Numbering restarts
at 1 per input. The browser puts the result in the source box and calls `/extract`.
Typed text skips OCR.

## 3. Extraction: text to structured facts

`POST /extract` calls `extract_entities(text)`. It supplies a system prompt,
the source text and the Pydantic `Extraction` schema:

```python
response = client.chat.completions.parse(
    model=model, messages=messages,
    response_format=Extraction, max_tokens=max_tokens,
)
```

The parsed model becomes JSON through `model_dump(mode="json")`. OCR's `create`
returns text; extraction's `parse` returns structured, validated data.

Source: **“The Yamaha P-150 is 1385 mm wide.”** The relevant extracted record is:

```json
{"name":"Yamaha P-150","width":[{
  "value":"1385","unit":"mm","evidence":"The Yamaha P-150 is 1385 mm wide."
}]}
```

The complete response wraps this in `entities` and includes empty lists for
unmentioned properties. Lists preserve repeated/conflicting claims. Quantities
use `Decimal` internally and strings in JSON, preserving decimal precision.
Entity-valued facts retain names such as “Yamaha”; they do not yet have QIDs.
The extraction prompt instructs the LLM to return explicit polyphony counts such
as `six-voice` as value `6` and unit `voice`. There is no local conversion
fallback: an unconverted compound in the numeric value fails schema validation.

Extraction never queries QLever. Supporting evidence is selected by the model
and still needs human review.

## 4. Exact matching and stored details

`POST /match` calls `resolve_extraction`. It loops over keyboards, then properties
and claims. `search_local(name)` sends a case-insensitive exact label/alias query:

```sparql
?entity (rdfs:label|skos:altLabel) ?label .
FILTER(LCASE(STR(?label)) = LCASE("Yamaha P-150"))
```

The real query restricts the local QID namespace and English, Danish or untagged
labels. RDFLib serializes the input as a literal so quotes cannot become SPARQL.

- One exact candidate: attach its ID.
- Multiple candidates: preserve them and report ambiguity.
- No match: leave the ID empty and try fuzzy keyboard suggestions.
- Query failure: preserve extracted facts and report a warning.

`PROPERTY_FIELDS` maps `width` to `P2`; `property_definitions()` loads the
property datatypes from `property_list.json`. Resolution reads this catalog
directly, without a separate mapping consistency validator. Saving still checks
the live graph property schema and validates submitted values.
Only entity-valued facts need another name lookup. A request-local dictionary
avoids looking up the same name repeatedly.

Matching attaches IDs without changing source values. If the source says 1385 mm
but the graph says 1400 mm, both remain available for review.

`GET /entities/{qid}` calls `RDFStore.inspect` separately. A targeted query follows
the keyboard, its statements, quantity/reference metadata and linked offers.
`records` produces readable rows with values, units, statement IDs and versions.
The frontend uses this one response for comparison, replacement and read-back.

## 5. Levenshtein distance

`distance(a, b)` counts the minimum character insertions, deletions and
substitutions needed to turn one name into another. Every edit costs 1.
`yamaha p-150` and `yamaha p-151` have distance 1: replace the final character.
They may still be different models, so similarity is not identity.

At each character pair the code chooses the cheapest operation:

```python
current.append(min(
    current[-1] + 1,                         # insert
    previous[j] + 1,                         # delete
    previous[j - 1] + (char_a != char_b),     # match or substitute
))
```

`previous` is the preceding distance-table row; `current` is the row being built.
The last cell is the answer. Time is O(len(a) × len(b)); working memory is O(len(b)).

`normalize` ignores case/repeated whitespace and retains punctuation.
`suggest_names` keeps distances below 3, chooses the best alias for each QID,
and returns at most three distinct QIDs. A length difference of 3 or more allows
early rejection. Suggestions never confirm an identity automatically.

The five-minute lazy cache contains keyboard names/aliases, not the full graph.
Local saves and exports invalidate it.

## 6. What the frontend contributes

The browser calls `/extract`, then `/match`, and makes an editable review draft.
Changing a field does not change RDF. The user confirms a keyboard, selects
claims, and confirms entity-valued fields through `/entities?query=...`.

`startExtraction` in `app.js` handles text/uploads. `planClaimChange` in
`review-plan.js` chooses add/replace. `writePayload` in `rdf-review.js` collects
selected edits. The save handler shows a confirmation dialog, then sends
`/changes`, including the inspected statement version for replacements.
RDF construction stays in Python.

## 7. Saving: draft to live RDF

`RDFStore.save` runs this sequence under the graph write lock:

1. Validate the confirmed request and read the current graph.
2. If this request ID was seen before, load its original operation journal.
3. Otherwise, call `build_change` to construct a changed graph in memory.
4. Record the exact added/deleted triples before sending the update.
5. Send one SPARQL DELETE/INSERT to QLever.
6. Read back and verify the operation marker and expected triple changes.

`build_change` validates the target name/ID, each property and each value.
A replacement must identify an editable statement belonging to that target and
property, with the same version the user inspected. A changed value, unit, rank
or reference requires review again.

`value_terms` returns validated RDFLib terms. Width requires a compatible length
unit. A manufacturer requires a confirmed entity ID. Counts must be whole numbers.
These are data rules, not debugging checks.

`add_statement` writes both a direct triple and full statement metadata.
Conceptually, a width becomes:

```turtle
kb:Q1 kbt:P2 "1400"^^xsd:decimal .
kb:Q1 p:P2 statement:example .
statement:example ps:P2 "1400"^^xsd:decimal ;
                  psv:P2 value:example ;
                  wikibase:rank wikibase:NormalRank .
value:example wikibase:quantityAmount "1400"^^xsd:decimal ;
              wikibase:quantityUnit wd:Q174789 .
```

`kbt:` means `/prop/direct/`, `p:` means `/prop/`, `ps:` means `/prop/statement/`,
and `psv:` means `/prop/statement/value/` under the keyboard namespace.
`wd:Q174789` means millimetres. Actual statement/value identifiers are generated.
Reference nodes also retain source text, evidence and manual/reviewed origin.

A replacement removes the chosen statement's links/triples and its obsolete
direct value. Other statements remain; shared quantity/reference nodes remain
intact. Qualified, specially ranked and ambiguous-quantity statements are protected.

For a new entity, `next_ids` scans numeric QIDs and allocates the next unused ID
while holding the lock. New manufacturer/color entities receive distinct IDs too.
A price is saved on a linked offer, with P24 identifying its keyboard, rather
than treated as a universal price for the model.

RDFLib serializes the triples into one update:

```sparql
DELETE { ...old triples... }
INSERT { ...new triples... }
WHERE { }
```

`verification_report` checks that additions exist and obsolete deletions are gone.
Equivalent decimal representations such as `100` and `100.0` compare equal.

### Why the request ID remains

A response can disappear after QLever saved an entity. Retrying with a new ID
could create it twice. A save therefore has a request ID, a small disk journal
and an RDF operation marker. Retrying the same body/ID verifies that operation
instead of applying it again. If no marker exists but the graph changed since
an uncertain attempt, the retry is rejected.

This replaces the old preview/expiry/confirmation system. Journals describe
confirmed save operations; there is no persisted browser draft or preview endpoint.

## 8. Permanent RDF export and index switching

Live updates survive normal server restart through QLever's persistent update
log. They do not immediately rewrite `keyboards-index/keyboards.nt`.

`POST /export` starts `export_graph`; its background thread calls
`QLeverRuntime.rebuild`:

1. Lock writes and read the complete live graph.
2. Serialize it as N-Triples in a new generation directory.
3. Run Docker's `qlever-index` to build a fresh index.
4. Start a temporary server and compare its graph with the exported graph.
5. Preserve the old source/index and record recovery information.
6. Switch the main server to the verified generation and verify again.
7. Replace the repository's `keyboards.nt` and publish `active.json`.

The browser polls `/status`. If switching fails, the runtime restores the
previous server and RDF source. If interrupted, running
`python -m functions.setup_graph` recovers the previous generation.

This recovery code is longer because it protects saved data. It is separate
from extraction and matching. QLever UI queries the same live server; it is not
an independent RDF store. Git commits/pushes are separate from RDF export.

## 9. Do you need to study tests?

Tests are never imported by the application, so they are not required to follow
normal control flow. They are useful worked examples:

- `test_ocr.py`: images, PDF page order and completion logs.
- `test_grouped_resolution.py` / `test_similar_names.py`: exact/fuzzy matching.
- `test_rdf_writes.py`: RDF construction, selected replacement and safe retries.
- `test_entity_inspection.py`: related RDF reads and statement protection.
- `test_graph_http.py`: API calls using a temporary in-memory graph.
- `test_rebuild.py`: export/recovery with mocked Docker commands.

For an oral explanation, follow one example through sections 2–8.
[api-reference.md](api-reference.md) gives exact request fields;
[how-to-run.md](how-to-run.md) gives commands.

### Input and presence-only connection claims

Selecting or dropping a file queues it in the browser. Clicking Extract & match
starts OCR, then extraction, then matching; the status shows each active stage.
After successful OCR the selected file is cleared and the transcription stays in
the source box, so a subsequent extraction retry can use that text.

Connection fields are numeric counts. The prompt asks the model to omit yes/no
availability claims. `KeyboardExtraction.omit_presence_only_counts` also removes
yes/no and true/false values from connection claim lists before decimal parsing,
so these flags do not fail the entire extraction or become invented counts.
Numeric claims remain. The source text remains available for review. This does
not restore the removed polyphony number-word converter.

All 31 declared extraction-schema fields now include a source example and
expected output in their Pydantic descriptions, including the shared evidence,
value and unit fields. These descriptions are included in the schema sent to
CampusAI. Connection examples distinguish a stated numeric count from yes/no
availability; other examples clarify missing units, polyphony number words,
accessories, identity and prices. They guide the model but do not guarantee
factual or structural accuracy; schema validation and human review still apply.

Field descriptions explicitly instruct omission when the source lacks the required
value type: use empty property lists instead of guessed defaults. Do not invent
names or evidence; a quantity's unit remains null when the source omits it.
These are extraction instructions, not proof that the model followed the source.