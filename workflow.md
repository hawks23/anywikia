# Workflow

```mermaid
flowchart TD
    A[Typed text] --> D[POST /extract]
    B[Select or drop PDF/image] --> B1[Click Extract and match] --> C[POST /ocr]
    C --> D
    D --> E[POST /match]
    E --> F[Review extracted facts and confirm identity]
    G[GET /entities/QID] --> F
    H[GET /entities?query=name] --> F
    F --> I[POST /changes]
    I --> J[Live QLever graph and persistent update log]
    J --> K[POST /export]
    K --> L[Export RDF and build a fresh index]
    L --> M[Verify index then switch server]
    M --> N[keyboards-index/keyboards.nt is updated]
    S[GET /status] -. readiness and export progress .-> F
```

The browser calls `/extract` and `/match` separately. Extraction finds facts in
the source. Matching attaches known IDs or suggestions without replacing the
source's values with database values.

Review is a browser draft. Changing a field does not write RDF. The user confirms
the keyboard identity, selects changes, and approves a save. Only `/changes`
creates or modifies entities. The same endpoint handles new and existing keyboards.

After saving, `/entities/{qid}` reads the current values. `/export` is a separate,
explicit step because rebuilding an index takes longer than applying an update.

For the functions behind these arrows, read [backend-guide.md](backend-guide.md).
For exact JSON, read [api-reference.md](api-reference.md).
