# NidusLab PDF chatbot

Ask questions about a PDF and get answers with citations to physical PDF pages. The browser opens with *Machine Learning Essentials* selected. Upload another PDF to process it locally and ask about it independently. See the [roadmap](PROJECT_STATE.md#development-roadmap) for implementation status.

To try the assignment, start with [Local setup](#local-setup), then follow [Run the browser and API](#run-the-browser-and-api) using your copy of the textbook.

## Design choices

- **Tables.** Docling extracts the table grid. Local checks compare the grid with text and coordinates from the PDF before accepting a repair. A valid table becomes a Markdown chunk with its headers, rows, caption, and page together, so retrieval preserves which value belongs to which row and column.
- **Figures.** The index makes captions and native text inside figures searchable. For a visual question that matches a retrieved figure, PyMuPDF renders one crop from the source PDF and sends it to Gemini with the evidence. Optional offline figure descriptions add searchable text and are cached by PDF and crop.
- **Chunking and search.** Prose uses windows of up to 400 lexical tokens with 50 tokens of overlap. This keeps enough context for a definition or explanation while preserving wording near a chunk boundary. Tables, figures, formulas, and worked examples stay whole. BGE embeddings in FAISS match by meaning, and BM25 helps with exact terms such as figure labels and algorithm names.
- **Calculations.** Gemini proposes a quoted formula and input values. Python checks those against the question and retrieved evidence, evaluates the expression, and shows the substitution and result. The answer retains a citation to the source formula or example.

## Local setup

Open PowerShell in the repository root. Use a Python 3.12 interpreter and confirm that the command launches a real executable. If `python` resolves to a Windows Store alias, set `$python312` to the full path of an installed Python 3.12 executable.

```powershell
$python312 = 'python'  # Use the full executable path if needed.
& $python312 -c "import sys; print(sys.executable, sys.version)"
& $python312 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip --version
& $py -m pip install -r requirements.lock
& $py -m pip install --no-deps -e .
& $py -m pip check
& $py -m pytest -q
```

The lock records the base package and pytest dependencies verified on Windows with Python 3.12. To refresh it, use a fresh environment and `& $py -m pip install -e ".[dev]"` before freezing.

## Local configuration

The setup checks run without a PDF or Gemini credentials. `Settings()` reads the process environment and an optional `.env` in the current directory. The environment takes precedence, and the default data directory is `data` relative to the working directory.

For Gemini figure descriptions or answers, copy [`.env.example`](.env.example) to `.env` if you do not already have one. Keep `GOOGLE_API_KEY` in an ignored local `.env` or the server environment. Store local PDFs, indexes, and generated outputs under `data/` or in a temporary directory.

## PDF ingestion

Install the ingestion extra to parse PDFs locally. The first run fetches public layout and table weights and may download OCR weights. The input PDF stays local and the parser runs on CPU. The default OCR language is English. Pass `ocr_language` to `ingest_pdf` for another RapidOCR-supported language. [Docling model setup](https://docling-project.github.io/docling/usage/advanced_options/)

```powershell
& $py -m pip install -e ".[dev,ingestion]"
& $py -c "from app.ingestion import ingest_pdf; r = ingest_pdf('data/input.pdf'); print(r.status, r.page_count, len(r.elements), r.issues)"
```

`ingest_pdf` reads one PDF and returns its SHA-256 fingerprint, extraction status, per-page coverage, and elements in reading order. Regions use physical page numbers starting at 1 and top-left-origin PDF coordinates. An unnumbered figure or table can have a caption and an empty label. `no_text` identifies processed pages where extraction found no usable text. `not_processed` identifies physical pages missing from the parser result. A result is `partial` when Docling reports incomplete processing, physical pages are absent from the conversion, or the entire document has no readable text.

The ordinary pytest suite skips the checks that load model weights. To include them, set the following variables and run the suite. Set `NIDUSLAB_TEXTBOOK_PDF` to your local copy of the assignment PDF. Without that variable, the synthetic layout and OCR check still runs.

```powershell
$env:NIDUSLAB_VERIFY_INGESTION = '1'
$env:NIDUSLAB_TEXTBOOK_PDF = 'data/Machine_Learning_Essentials.pdf'
& $py -m pytest -q
```

## Structured PDF evidence

Pass the output of `ingest_pdf` and the same source file to `enrich_pdf`. It checks the source fingerprint before adding table Markdown and formula evidence. Raw table rows and source regions remain available alongside any repair. Use `enrich_formulas=True` to run the optional local Docling formula model. Its first run downloads weights.

```python
from app.ingestion import enrich_pdf, ingest_pdf

path = "data/input.pdf"
evidence = enrich_pdf(path, ingest_pdf(path, enrich_formulas=True))
```

For figure descriptions, install `.[vision]` alongside `.[ingestion]` and configure `GOOGLE_API_KEY` on the server or in the ignored `.env`. Pass `GeminiFigureDescriber(settings.google_api_key)` and `FigureCache(settings.data_dir / "figure-descriptions")` as `figure_provider` and `figure_cache`. With the figure provider enabled, Gemini receives each selected figure crop and caption. Completed descriptions are cached under the source PDF fingerprint. [Gemini image input documentation](https://ai.google.dev/gemini-api/docs/image-understanding)

## Local retrieval

Install the ingestion and retrieval extras in your project environment. Use the same index command for the textbook and other PDFs, with a distinct document ID for each PDF.

```powershell
& $py -m pip install -e ".[ingestion,retrieval,dev]"
& $py -m app.retrieval index textbook 'data/Machine_Learning_Essentials.pdf'
& $py -m app.retrieval search textbook "Does ridge or lasso set coefficients exactly to zero?"
```

Search returns ranked evidence with stable IDs and citation metadata. Use `--method dense` or `--method bm25` to inspect either ranking, or `--limit` to change how many chunks are returned. Indexes default to `data/indexes`. Run the index command again to regenerate an artifact. Its manifest records the PDF hash, model revision, page coverage and chunk counts by type.

The first index build downloads Docling weights and the pinned local BGE embedding model. Add `--enrich-formulas` for the optional local formula model. Captions and native text inside figure regions are searchable by default. For optional offline figure descriptions, install the vision extra and use `--describe-figures` with the server-side Gemini key.

Run the end-to-end check with two synthetic PDFs once the model weights are available.

```powershell
$env:NIDUSLAB_VERIFY_RETRIEVAL = '1'
& $py -m pytest -q tests/test_retrieval_integration.py
```

## Local answering

Install `.[retrieval,vision]` and build the selected index as shown above. The answer chain sends the question and its retrieved evidence excerpts to Gemini. The caller supplies the loaded index.

```python
from app.chains import answer_question, gemini_generator
from app.config import Settings
from app.retrieval import SentenceTransformerEmbeddings, load_index

settings = Settings()
if settings.google_api_key is None:
    raise SystemExit("Configure GOOGLE_API_KEY to generate answers.")
index = load_index(settings.data_dir / "indexes", "textbook", SentenceTransformerEmbeddings())
generator = gemini_generator(settings.google_api_key)
response = answer_question("Does ridge or lasso set coefficients exactly to zero?", index, generator)
print(response.model_dump_json(indent=2))
```

The chain returns an answer and sources with physical PDF pages. The calculator supports complete arithmetic equations, formulas in a quoted Markdown table row with a calculation column, and prose models with an intercept, named weights, and units. Inputs need a name when the unit is shared or the formula is unitless. Insufficient evidence or an unverified calculation yields an empty source list. Provider failures raise errors.

To reproduce the local house-price check, build the textbook index, then point the integration test at the same PDF. The test uses local retrieval and supplies a calculation proposal in place of Gemini.

```powershell
$env:NIDUSLAB_VERIFY_RETRIEVAL = '1'
$env:NIDUSLAB_TEXTBOOK_PDF = 'data/Machine_Learning_Essentials.pdf'
& $py -m pytest -q tests/test_retrieval_integration.py -k house_price
```

## Run the browser and API

From the repository root, use the project virtual environment and configure `GOOGLE_API_KEY` in the local `.env`. Place your copy of the assignment textbook at `data/Machine_Learning_Essentials.pdf`. Build the index once on a fresh checkout. If you store the PDF elsewhere, use that path in the index command and set `DEFAULT_DOCUMENT_PDF` to the same file. If you set `DEFAULT_DOCUMENT_ID`, use that same ID in the index command.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -e ".[api,ingestion,retrieval,vision]"
# Run only if you need to build the default index.
& $py -m app.retrieval index textbook 'data/Machine_Learning_Essentials.pdf'
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Open the [PDF Reader](http://127.0.0.1:8000/). Pick a textbook example or upload a PDF, then wait until it is ready and send a question. Use Enter to send and Shift+Enter for a line break. Each reply shows its sources with physical page numbers. Use the document selector to switch between separate chats. The open tab keeps the uploads, transcripts, and drafts.

Older textbook indexes may lack figure crop coordinates. Build the index with the current version and keep the corresponding source PDF at `DATA_DIR/Machine_Learning_Essentials.pdf` or configure `DEFAULT_DOCUMENT_PDF`. See [the test report](TEST_REPORT.md) for the evaluation rubric and measured coverage.

### Test the API in Swagger

1. Open [Swagger UI](http://127.0.0.1:8000/docs). Expand **POST /ask**, click **Try it out**, and execute with `{"question":"Does ridge or lasso set coefficients exactly to zero?"}`. Look for lasso and a citation to physical page 18.
2. In **POST /documents**, click **Try it out**, select a small readable PDF in the `file` field, and execute. Copy the `document_id` from the HTTP 202 response.
3. In **GET /documents/{document_id}**, paste that ID and execute until the response shows `ready`. Processing may take longer on the first run while local model weights load.
4. In **POST /ask**, send a question about the upload and include its ID, for example `{"question":"What is the payment deadline?","document_id":"<copied ID>"}`. Check the answer and physical citation page against that PDF. Run the question from step 1 again with the ID omitted to confirm the textbook still works.

Use the same Swagger tab for the upload, status, and question requests. The browser sends the session cookie automatically. Opening Swagger in a private window and reusing the upload ID should return HTTP 404.

Uploads are parsed and indexed locally. `POST /ask` sends retrieved excerpts to Gemini and can include one matching figure crop for a visual question. For textbook crops, keep the source PDF at `DATA_DIR/Machine_Learning_Essentials.pdf` or set `DEFAULT_DOCUMENT_PDF` to the PDF used to build the default index. Earlier indexes remain usable for text and any saved descriptions. Rebuild the textbook index or re-upload a PDF processed before this change to add figure crop coordinates. If Gemini returns a temporary error, `POST /ask` returns 503. The server log records the upstream HTTP code when Gemini supplies one.

## Limitations

- Complex layouts can leave table grids, formulas, or figure regions unresolved. OCR defaults to English. A figure answer can depend on a readable crop and on having the exact PDF used to build the index.
- The calculator handles supported arithmetic expressions and checks their inputs. In the live textbook retry, the API still returned abstentions for two supported calculations, and a third calculation request returned HTTP 502. The initial run scored 13/20, and 17 of 20 distinct questions passed across that run and a targeted retry. Details and reproduction steps are in the [test report](TEST_REPORT.md).
- Live answers depend on Gemini availability. Isolated Windows API test runs also encountered an intermittent native crash. The full local suite passed in a separate run.

## Optional Docling benchmark

Install the benchmark extra in a separate environment to reproduce PDF extraction. Put the textbook PDF at the input path below or substitute the path to your local copy. Docling downloads model weights on first use.

```powershell
$benchmarkEnv = Join-Path ([System.IO.Path]::GetTempPath()) 'niduslab-docling-venv'
& $python312 -m venv $benchmarkEnv
$benchmarkPython = Join-Path $benchmarkEnv 'Scripts\python.exe'
& $benchmarkPython -m pip install -e ".[benchmark]"
& $benchmarkPython scripts/benchmark_docling.py 'data/Machine_Learning_Essentials.pdf' 'data/benchmark-baseline'
& $benchmarkPython scripts/benchmark_docling.py 'data/Machine_Learning_Essentials.pdf' 'data/benchmark-formulas' --enrich-formulas --pages 11 20
```

See the [benchmark report](DOCLING_BENCHMARK.md#reproduce) for the tested extraction settings and results.
