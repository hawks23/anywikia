# Current limits

- This is a localhost application with one Uvicorn worker and a managed Docker
  QLever server. It is not a multi-user deployment.
- OCR and extraction call CampusAI. OCR quality depends on image clarity and the
  selected model. Extracted evidence is supporting context, not proof of truth;
  a person must review the facts.
- OCR accepts one PDF, PNG, JPEG or WebP up to 20 MiB. `pdf2image` renders all PDF
  pages before the OCR loop, so large page counts can use considerable memory.
  If a page fails, the request fails; there is no resume or background OCR queue.
- Polyphony number-word conversion is delegated to the extraction model. The
  schema rejects unconverted compounds such as `six-voice` in numeric fields;
  there is no local conversion fallback.
- Extraction accepts at most 20,000 characters. Long OCR output remains visible
  for the user to shorten. There is no automatic chunking or summarization.
- Exact matching uses English, Danish and untagged labels/aliases. Fuzzy keyboard
  matching uses Levenshtein distance below 3 and returns at most three distinct
  QIDs. It is spelling similarity, not semantic understanding or a vector database.
  Model variants can be close in spelling, so suggestions require confirmation.
- Fuzzy matching caches only keyboard names and aliases for five minutes, not
  the RDF graph. Local saves/export invalidate that cache. External edits can
  remain absent from suggestions until the cache expires.
- Saving and exporting use a full graph snapshot bounded at 100,000 triples.
  Entity inspection has a separate 100,000-related-triple limit. These checks
  reject an oversized result rather than save a truncated graph.
- Only catalog-supported properties can be edited. Unit choices are explicitly
  configured, and units are not converted automatically. Counts are whole numbers;
  physical measurements require compatible units. Price currencies are DKK, EUR,
  USD and GBP. Prices are attached to linked offers.
- Qualified, specially ranked, ambiguous-quantity and blank-node edits are not
  supported. The backend rejects replacements it cannot represent safely.
- Ordinary replacement checks the selected statement's version. An uncertain
  retry also checks the graph revision if no operation marker is found. This can
  require inspection after an unrelated intervening edit.
- Application writes share a lock. Direct writes from other programs do not take
  that lock; avoid concurrent external modifications while saving/exporting.
- Browser drafts and pending request IDs live in the tab. Reloading loses them.
  The server retains operation journals, live update logs, original RDF and old
  index generations. These are recovery data, not disposable caches.
- Live save persistence and RDF-file export are different. `keyboards.nt` changes
  only after successful export and index verification. Git commits/pushes remain
  separate manual actions.

Tests cover the local logic using temporary data and mocked external services.
They cannot prove that your current CampusAI model or Docker installation is
available; use the run guide to check the real environment.
