# API reference

Base URL: `http://127.0.0.1:8000`. Routes live in `web_server.py`.
Open `/docs` for interactive schemas and `/openapi.json` for OpenAPI JSON.
Examples use fictional values; use actual IDs and versions from your graph.

## Shared rules

JSON requests use `Content-Type: application/json`; `/ocr` uses multipart form data.
Get `/status` and copy `csrf` into the `X-Anywikia-CSRF` header for `/ocr`,
`/changes` and `/export`. In Swagger UI, enter it through **Authorize**.
The token changes on server restart. It is separate from CampusAI credentials
and the private QLever update token.

Only local hosts are accepted. Browser POSTs from another origin are rejected.
The JSON body limit is 500,000 bytes; multipart has a separate upload limit.
Request validation errors use HTTP 400 instead of FastAPI's default 422.

| Method and path | Input | Result | Writes RDF? |
| --- | --- | --- | --- |
| POST `/ocr` | Uploaded `file` | `{text}` | No |
| POST `/extract` | `{text}` | Grouped source facts | No |
| POST `/match` | Extraction result | Facts, IDs, suggestions | No |
| GET `/entities?query=...` | Name/alias/QID | `{matches}` | No |
| GET `/entities/{qid}` | Local QID | Name and stored statements | No |
| POST `/changes` | Confirmed edits | Entity ID and verification | Live graph |
| POST `/export` | `{confirmed: true}` | Export job status | File and index |
| GET `/status` | None | Readiness, catalog, job, token | No |

## POST /ocr

Turns an image/PDF into text. Upload one multipart field named `file`, with a
nonempty PDF, PNG, JPEG or WebP up to 20 MiB. The temporary upload is removed
after processing. Send the browser token header described above.

Example response:

```json
{"text":"Page 1\n\nThe keyboard has 88 keys."}
```

**Call path:** `ocr_endpoint` → `transcribe_document` → `transcribe_image` in
`functions/ocr.py`. pdf2image/Poppler renders PDF pages, Pillow prepares images,
and the OpenAI client sends one image request per page to CampusAI. Completion
is logged per page in the terminal. The frontend passes the text to `/extract`;
OCR itself does not invoke extraction or write RDF.

## POST /extract

Identifies supported musical-keyboard facts in source text.

```json
{"text":"The Yamaha P-150 is 1385 mm wide."}
```

`text` must be nonblank and at most 20,000 characters. Abbreviated response:

```json
{"entities":[{
  "name":"Yamaha P-150",
  "width":[{"value":"1385","unit":"mm","evidence":"The Yamaha P-150 is 1385 mm wide."}],
  "keys":[], "manufacturer":[]
}]}
```

The real response includes every supported property list. Empty means not
mentioned. Repeated/conflicting claims stay separate. Quantities are decimal
strings in JSON; entity-valued facts contain names, not guessed QIDs.
No qualifying keyboard returns `{"entities":[]}`. The LLM must return numeric
polyphony amounts with separate units (for example `6` and `voice` for
`six-voice`). Unconverted compounds fail numeric validation; no local conversion
is performed.

**Call path:** `extract_endpoint` → `extract_entities` → `structured_completion`
in `functions/extract_input.py`. OpenAI's `chat.completions.parse` uses the
Pydantic `Extraction` schema in `functions/pydantic_models.py`. No QLever call.

## POST /match

Connects extracted names to local IDs. Property datatypes are read directly from
the local catalog, without a separate Python-mapping consistency check. Numeric
claim values, including polyphony, must already be numbers or decimal strings.
Send the `/extract` response directly,
without another wrapper. For manual examples, unmentioned lists may be omitted:

```json
{"entities":[{"name":"Yamaha P-150","width":[{
  "value":"1385","unit":"mm","evidence":"The Yamaha P-150 is 1385 mm wide."
}]}]}
```

Abbreviated response:

```json
{"knowledge_base":"https://keyboards.wikibase.cloud","entities":[{
  "name":"Yamaha P-150", "subject_id":"Q1",
  "subject_candidates":[{"id":"Q1"}], "warnings":[],
  "properties":{"width":{
    "property_id":"P2","label":"width","value_type":"Quantity",
    "claims":[{"value":"1385","unit":"mm","evidence":"The Yamaha P-150 is 1385 mm wide.",
      "value_id":null,"value_candidates":[],"warnings":[]}]
  }}
}]}
```

**Call path:** `match_endpoint` → `resolve_extraction` in `resolve_local.py`, then
`add_name_suggestions` in `similar_names.py`.
One exact match assigns `subject_id`; ambiguous matches stay as candidates.
No exact match may add `name_suggestions` with `id`, `name`, `matched_name` and
`distance`. Suggestions never confirm an identity. Lookup failures appear in
warnings; fuzzy failures add `suggestion_error`.

Entity-valued claims such as manufacturer also get exact name lookup. Numbers,
URLs and ordinary text do not. Property IDs come from the catalog mapping.
Matching preserves extracted values; it does not substitute stored values.

## GET /entities?query=...

Finds candidates for entity-valued properties, such as a manufacturer:

```text
GET /entities?query=Yamaha
```

```json
{"matches":[{"id":"Q2","name":"Yamaha"}]}
```

`query` is nonblank, 1–250 characters. `RDFStore.search` reads local labels/aliases
and searches case-insensitively by substring or exact QID, returning at most 30
results. This differs from keyboard Levenshtein matching. Selecting a candidate
confirms it in the browser draft; this GET does not save anything.

## GET /entities/{qid}

Reads values for comparison, replacement choices and checking saved facts.
A QID has the form `Q1`, with a positive integer.

```json
{"id":"Q1","name":"Yamaha P-150","statements":[{
  "statement":"https://keyboards.wikibase.cloud/entity/statement/EXAMPLE",
  "version":"EXAMPLE_VERSION_FROM_SERVER",
  "subject":"https://keyboards.wikibase.cloud/entity/Q1",
  "property_id":"P2","label":"width","value":"1385",
  "value_label":null,"value_id":null,
  "unit_uri":"http://www.wikidata.org/entity/Q174789","replaceable":true
}]}
```

**Call path:** `entity_endpoint` → `RDFStore.inspect` → QLever SPARQL → `records`.
One query reads the keyboard, linked offers, statement/quantity/reference data
and labels. `value_id` and `value_label` describe entity-valued facts.
`statement` identifies one stored claim; `version` fingerprints its current data.
Copy both into replacements. `replaceable=false` protects statements this editor
cannot safely replace, such as qualified or specially ranked statements.
Imported direct-only triples remain visible with null statement/version/unit
fields and `replaceable=false`; the API does not invent missing metadata.

## POST /changes

Saves selected facts to an existing keyboard or creates a new one. There is one
save request, with no separate preview or confirmation endpoint.

Example: create a keyboard with 73 keys:

```json
{
  "request_id":"0123456789abcdef0123456789abcdef",
  "mode":"new","confirmed":true,"name":"Example Keyboard","target_id":null,
  "aliases":[],"source":"The Example Keyboard has 73 keys.",
  "claims":[{"property_id":"P1","value":"73","unit":"keys",
    "action":"add","evidence":"The Example Keyboard has 73 keys."}]
}
```

Generate a fresh ID for each new confirmed save: Python `uuid.uuid4().hex`, or
JavaScript `crypto.randomUUID().replaceAll("-", "")`.

| Top-level field | Meaning |
| --- | --- |
| `request_id` | Required 32 lowercase hexadecimal characters; retry with the identical ID and body |
| `mode` | Required `existing` or `new` |
| `confirmed` | Must be the JSON boolean `true` |
| `target_id` | Existing QID for `existing`; omit or use null for `new` |
| `name` | Required, 1–250 characters; existing target must match a stored label/alias |
| `aliases` | Optional list, maximum 20, default empty |
| `source` | Optional original text, maximum 20,000 characters |
| `claims` | Required list of 1–100 selected edits |

| Claim field | Meaning |
| --- | --- |
| `property_id` | Catalog PID, for example `P2` |
| `value` | Required string, maximum 4,000 characters; numbers contain only the amount |
| `unit` | Optional; measurements/prices require a supported unit |
| `action` | `add` (default) or `replace` |
| `statement` | Replacement only: copy the inspected statement URI |
| `expected_version` | Replacement only: copy its inspected `version` |
| `value_id` | QID for an entity-valued property, such as manufacturer |
| `value_confirmed` | True after confirming that value entity; default false |
| `create_value_entity` | True with `value_confirmed` to create a new named value entity; omit `value_id` |
| `evidence` | Optional supporting context, maximum 20,000 characters |
| `manual` | True for a manually entered/edited fact; default false |

To replace a value, use `mode: "existing"`, its stored name and `target_id`.
The selected claim includes:

```json
{
  "property_id":"P2","value":"1400","unit":"mm","action":"replace",
  "statement":"COPY_THE_REAL_STATEMENT_URI",
  "expected_version":"COPY_ITS_REAL_VERSION"
}
```

**Call path:** `changes_endpoint` → `RDFStore.save` → `build_change` →
`value_terms` / `add_statement` → `QLeverRuntime.update` → `verification_report`.

The server validates under the write lock, allocates new QIDs, stores an operation
journal, applies one SPARQL DELETE/INSERT, then reads the graph back. Success:

```json
{
  "status":"updated","verified":true,"entity_id":"Q123",
  "operation_id":"0123456789abcdef0123456789abcdef",
  "summary":[{"property":"P1","action":"add","value":"73","unit":"keys",
    "subject":"Q123","replaces":null}],
  "missing_triples":0,"remaining_deleted_triples":0,"mismatched_predicates":[]
}
```

`already_applied` means the operation marker exists and no update was resent.
`applied_unverified` means the marker exists but read-back differs; inspect the
entity before further changes. A missing response does not prove failure. Retry
the same ID and body so a new entity is not created twice.

## POST /export

Makes the live graph the new RDF source and index:

```json
{"confirmed":true}
```

The immediate result describes the job, usually `{"status":"running","message":"..."}`.
Poll `/status` while `rebuild.status` is `running`. It ends as `complete` or
`failed`; interrupted/recovered processes may show `interrupted` or `recovered`.
The `rebuild` field describes the index-building part of export.

**Call path:** `export_endpoint` → `rdf_service.export_graph` → background thread
→ `QLeverRuntime.rebuild`. This is the only background job. It exports, builds,
verifies, switches and replaces `keyboards.nt`. Writes are locked during the job.
Failures preserve or restore the previous graph.

## GET /status

Initializes the UI and reports graph/export readiness:

```json
{
  "ready":true,"message":"","endpoint":"http://127.0.0.1:7072",
  "properties":[{"field":"width","property_id":"P2","label":"width",
    "value_type":"Quantity","units":["mm","cm","m"],"count":false}],
  "rebuild":null,"csrf":"COPY_THIS_TOKEN"
}
```

The real property list contains every supported property. `ready=false` includes
a setup/recovery message. The route checks readiness; it does not start Docker.

## Errors

Expected errors share this shape:

```json
{"error":"Readable explanation"}
```

- **400:** invalid input, confirmation/unit/version errors, busy writer, invalid entity.
- **403:** foreign host/origin or missing/stale browser token.
- **404/405:** unknown route or wrong method.
- **502:** CampusAI or QLever HTTP failure.
- **503:** unavailable runtime, missing Poppler, or uncertain save result.
- **504:** CampusAI timeout.

The frontend keeps the pending payload for uncertain failures. A 400/403 rejection
allows correction and review before a new save.

### Connection availability versus counts

For both structured extraction and `/match` input, yes/no and true/false flags
in connection-count lists are omitted before numeric validation. They do not
mean one or zero ports. Numeric counts are retained; other invalid numeric
strings still fail validation. File selection in the browser sends no request
until Extract & match is clicked.
