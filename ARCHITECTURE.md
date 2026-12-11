# Backend architecture

Use Python and FastAPI for the assignment API, LangChain for retrieval and generation, Docling and PyMuPDF for automated parsing and rendering, and Gemini Flash-Lite for answers. Sentence Transformers embeddings, FAISS, and BM25 run locally. Verify the chosen model and available quota against the configured Gemini project during integration.

~~~mermaid
flowchart LR
    PDF[Default textbook or uploaded PDF] --> Parse[Docling layout and structure]
    Parse --> Chunks[LangChain documents]
    Chunks --> Index[Per-document FAISS and BM25]
    Ask[FastAPI POST /ask] --> Select[Resolve authorized document]
    Select --> Retrieve[LangChain retrieval]
    Index --> Retrieve
    Retrieve --> Answer[Gemini with retrieved evidence]
    Retrieve -->|Visual question and matching figure| Crop[One PyMuPDF figure crop]
    Crop --> Answer
    Answer --> Check[Citation validation and Python calculation]
    Check --> Response[Answer and sources]
~~~

## Project structure

The tree shows the intended layout. Create each remaining path when its first implementation or test needs it. See [project state](PROJECT_STATE.md) for implemented paths and verification results.

~~~text
.
├── AGENTS.md                     Contributor instructions and context routing
├── PROJECT_STATE.md              Roadmap, verified progress, and handoff
├── PRD.md                        Product requirements
├── ARCHITECTURE.md               System design, file layout, and API contract
├── FRONTEND_ARCHITECTURE.md      Browser behavior
├── DOCLING_BENCHMARK.md          Extraction results and reproduction steps
├── docs/superpowers/plans/       Phase checklists
├── pyproject.toml                Python package, dependencies, and test settings
├── requirements.lock             Resolved versions for the tested environment
├── .gitignore                    Local environments, secrets, and generated files
├── .env.example                  Configuration placeholders
├── app/
│   ├── __init__.py               Package entry
│   ├── config.py                 Settings and local paths
│   ├── main.py                   FastAPI and static file serving
│   ├── api/                      Request models, routes, and access checks
│   ├── documents/                Upload storage, processing jobs, and status
│   ├── ingestion/                Parsing, validation, enrichment, and chunking
│   ├── retrieval/                Embeddings, indexes, and rank fusion
│   ├── chains/                   LangChain orchestration and source validation
│   ├── tools/                    Bounded Python calculations
│   └── static/                   Browser HTML, CSS, and JavaScript
├── scripts/benchmark_docling.py  Standalone extraction benchmark
├── tests/                        Automated checks and small synthetic fixtures
├── evaluation/                   Question sets and evaluation runner
├── data/                         Ignored local PDFs, caches, and indexes
├── README.md                     Reproducible setup and usage
├── TEST_REPORT.md                Measured evaluation results
└── AI_USAGE.md                   AI contributions and decisions
~~~

## Document lifecycle

Pre-index the assignment textbook under a configured default ID. Process uploads through the same ingestion function in a background job. Keep the selection explicit in each request. A process-wide “last uploaded PDF” would let one user's actions change another user's answers.

- `POST /documents` accepts a multipart `file`. Validate the PDF content, configured size limits, readability, and encryption before starting the job. Use a server-generated storage path. Return HTTP 202 with `document_id`, `filename`, and `status` set to `processing`.
- `GET /documents/{document_id}` returns the same fields with status `processing`, `ready`, or `failed`. Include extraction warnings or a safe failure message when relevant. Bind uploads to the submitting session and check access on status and question requests.
- Store document metadata, chunks, caches, and indexes under the authorized document ID. Publish the completed index atomically. Mark the document failed if there is no usable evidence. Discard incomplete artifacts on failure.
- `POST /ask` accepts an optional `document_id`. Only omission selects the default textbook. Reject malformed IDs, return 404 for unknown or inaccessible uploads, and return 409 for documents still processing or failed. Never silently redirect an explicit selection.

The local API uses one Uvicorn worker and one background ingestion thread. An HTTP-only session cookie authorizes uploads, and SQLite stores the owner token hash, PDF fingerprint, and processing status under `DATA_DIR/documents`. Each upload has its own folder for the source PDF and index. A restart preserves ready uploads and marks interrupted jobs failed. Before asking an upload, the index loader compares its manifest with the stored PDF fingerprint. The default is pre-indexed under `DATA_DIR/indexes` using `DEFAULT_DOCUMENT_ID`, which defaults to `textbook`.

Uploads are limited to 20 MiB by default. Set `MAX_UPLOAD_BYTES` to change the file size limit. Invalid, unreadable, or encrypted PDFs return 422, and oversized requests return 413. Status warnings include a code and the physical PDF page when available.

## Offline ingestion

Phase 1 implements `app.ingestion.ingest_pdf(path)` for both document sources. It validates, hashes, and converts the same PDF bytes. PyMuPDF counts physical pages and selects pages with fewer than 12 native letters or digits for local, full-page RapidOCR. Docling converts runs of consecutive pages with the same OCR setting. The result carries physical-page coverage, ordered element metadata, original formula text, and raw table grids with header rows. Collecting `no_text` and `not_processed` separately lets later phases distinguish content gaps from incomplete conversion. Section hierarchy comes from Docling heading levels and continues across page runs.

Phase 2 adds `enrich_pdf(path, extraction)` with a fingerprint check. Coordinate-based table repairs require agreement with the raw text and leave the original grid available. Formula checks retain original and enriched variants and flag cases where the source and candidate disagree. Figure descriptions use an optional provider and an atomic local cache scoped by PDF fingerprint, crop, caption, model, and prompt version.

1. Validate and hash the PDF. Parse all pages with table structure enabled. Attempt OCR on pages with insufficient native text and record any coverage gaps. Preserve available section hierarchy, captions, 1-based physical PDF pages, and element bounds.
2. Inventory numbered captions when available. Match detections using Docling links and nearby coordinates. Retain useful unnumbered tables and figures using layout evidence. Report ambiguous matches and duplicates.
3. Preserve tables as rows and columns and serialize them as Markdown for retrieval. Validate headers, multiline cells, and column alignment. Use targeted structured vision extraction for unresolved regions and record remaining ambiguities.
4. Index figure captions and native text inside the detected regions. Store single-region figure bounds with their evidence. Upload processing makes zero Gemini requests. Offline index preparation can request and cache figure descriptions with `--describe-figures`.
5. Preserve formula blocks with variable definitions and units. Group worked examples with their inline expressions. Compare detected display math against benchmark samples before choosing a fallback.
6. Create LangChain Document objects with stable IDs and source metadata. Start at roughly 400 lexical tokens and 50 tokens of overlap for prose within a section and physical page. Use the source character spans when Docling divides one text element across pages. Keep structured items and worked examples whole, including their page lists. The pinned BGE model averages the embeddings of overlapping model-sized windows when one evidence item exceeds its input budget.
7. Save each document's normalized vectors, chunks, and manifest together in an atomically replaced archive. The loader validates the document identity and embedding model, materializes an exact cosine-similarity FAISS index from the vectors, and builds BM25 from the same chunks. The manifest records the installed extractor versions and page and chunk coverage.

The [Docling benchmark](DOCLING_BENCHMARK.md) supports using linked numbered captions as the first filter for this textbook. Use Docling bounds as the first choice for figure crops. Validate table grids before indexing, especially a single data row containing several row labels and columns with a header but no data. Keep the original bounds for targeted retries and preserve physical PDF page numbers in citations. Keep both native and enriched formula text. Select a representation after checking its syntax, labels, and operators. Send a targeted equation crop to the parser fallback if both representations fail.

## Online answering

1. Trim and validate the question. Resolve the authorized document before searching its FAISS and BM25 indexes. Combine the rankings with reciprocal rank fusion.
2. Send selected evidence and stable IDs to Gemini via LangChain. For visual questions that match a retrieved figure, render at most one bounded crop from the selected PDF and attach it to the same request. Verify the source PDF fingerprint before rendering. Treat all PDF content as untrusted data. Request structured output containing answerability, answer text, source IDs, and any proposed calculation. Validate cited IDs against the retrieved evidence from that document.
3. Request a verbatim formula passage and source-backed input quantities. Derive the expression in Python from a complete arithmetic equation or a prose model with an intercept and named weights. Verify each value and unit against the question or cited evidence. Evaluate the expression with bounded Decimal arithmetic and show the formula, substitution, and result.
4. Abstain with empty sources when evidence is insufficient. Report dependency errors separately from abstentions.

## API contract

~~~http
POST /ask
Content-Type: application/json

{"question":"What does the loan tree predict above 40k income and at a debt ratio of 0.5?"}
~~~

~~~json
{
  "answer": "Reject. The income exceeds 40k and the debt ratio exceeds 0.45.",
  "sources": [
    {"section":"7.1 Decision Trees","page":33,"type":"figure","label":"Figure 7.1.1"}
  ]
}
~~~

For an upload, send the returned ID with the question, for example `{"question":"What is the payment deadline?","document_id":"doc_abc123"}`. Both forms return the same answer and sources schema.

Allowed types are text, table, figure, and formula. Use an empty label for text, formulas, and unlabelled items. Use an empty section when no heading exists. Validate pages against the selected PDF's physical page count. Return 422 for invalid input, 503 for a temporarily unavailable dependency, and 502 for other upstream failures.

## Runtime

Read GOOGLE_API_KEY from the server environment or an ignored local .env. Put a placeholder in .env.example. Make one Gemini generation attempt per answer and report temporary provider failures as HTTP 503. Reuse cached descriptions when running optional offline figure enrichment. Keep the raw PDF and generated data local by default and document index regeneration for reviewers.
