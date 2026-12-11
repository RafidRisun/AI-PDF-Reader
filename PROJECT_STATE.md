# Project state

## Current scope

The [PRD](PRD.md) covers both the NidusLab textbook evaluation and uploads of other PDFs. Each question uses one document. The default textbook remains available through the original question-only API.

## Verified

- The [Docling benchmark](DOCLING_BENCHMARK.md) ran on the 48-page textbook. It found all numbered table and figure captions. Several grids and enriched equations need validation.
- The [benchmark script](scripts/benchmark_docling.py) measures extraction on a local PDF. Its numbered-caption check is specific to documents with matching numbering conventions.
- Phase 0 initialized Git in the project folder. `git check-ignore -v` matched local dotenv files, both virtual environments, caches, build artifacts, PDFs, and generated data. `git status --short --untracked-files=all` showed only project files, including the trackable `.env.example`.
- On Windows with Python 3.12.14, a fresh `.venv-check` installed all 13 pins using `pip install -r requirements.lock` and installed the package with `pip install --no-deps -e .`. `pip check` reported no broken requirements, and `python -m pytest -q` passed all 9 tests without a PDF, `.env`, or `GOOGLE_API_KEY`. An isolated import confirmed the installed package and default settings, and `pip freeze --exclude-editable` matched the lock.
- A pip dry run resolved the direct benchmark pins `docling==2.158.0` and `pypdf==7.3.1`. Phase 0 did not install the benchmark dependency tree or rerun extraction.
- Phase 1 verified `app.ingestion.ingest_pdf` on the 48-page textbook and a three-page synthetic PDF. The textbook run linked 15/15 numbered tables and 18/18 numbered figures to the correct physical pages. The synthetic run preserved an unnumbered table, recognized a raster-only page, and reported the blank page. [Phase 1 verification](DOCLING_BENCHMARK.md#phase-1-verification)
- With the ingestion extra installed, `pip check` reported no broken requirements and the ordinary pytest run passed 17 tests with 2 model tests skipped. The two opt-in model tests passed separately. The base environment still passed its 9 setup tests.
- Phase 2 repaired the four collapsed table bodies and the split appendix header on textbook excerpts. The local formula check compared four CodeFormulaV2 outputs with rendered equations. Local figure cropping, provider failure handling, and cache isolation passed. The regular suite passed 38 tests with 2 prior model integration checks skipped. [Phase 2 verification](DOCLING_BENCHMARK.md#phase-2-verification)
- The user ran the live Gemini check for Figure 7.1.1 on physical page 33. The description matched the thresholds and all four outcomes. The second call returned the same description with provider invocation disabled. [Phase 2 verification](DOCLING_BENCHMARK.md#phase-2-verification)
- The Phase 3 suite passed 51 tests on Windows with Python 3.12.14, including the opt-in retrieval check with Docling and local BGE embeddings. FAISS, BM25, and hybrid search each selected the correct fact and physical page in two PDFs with conflicting deadlines. Two earlier opt-in ingestion checks were skipped. `pip check` reported no broken requirements. [Phase 3 checklist](docs/superpowers/plans/2026-12-11-phase-3.md)
- The textbook index covered all 48 physical pages with 162 chunks. Hybrid search retrieved the expected evidence first for four reference questions. A separate training-cost question about kernel SVM left the appendix table outside the top five. [Textbook retrieval results](docs/superpowers/plans/2026-12-11-phase-3.md#textbook-retrieval-results)
- The Phase 4 local calculation check retrieved the worked example on physical PDF page 16. Python predicted 220 thousand dollars for a 100 m² house aged 20 years, matching the rendered page. The full suite passed 80 tests with 4 opt-in checks skipped. [Calculation verification](docs/superpowers/plans/2026-12-11-phase-4.md#calculation-verification)
- The Phase 5 focused API check passed. Two synthetic PDFs with conflicting deadlines produced distinct answers and physical pages. A second session received 404 for private uploads, and a question-only request still used the default index. The check used real upload validation and local indexes with simulated extraction, embeddings, and Gemini. [Phase 5 checklist](docs/superpowers/plans/2026-12-11-phase-5.md)
- The focused API file passed both scenarios after moving figure rendering to question time. A synthetic upload made zero Gemini calls. A text answer sent no crop, a figure answer sent one crop and cited its physical page, and a simulated Gemini 503 surfaced as an API 503.
- Phase 6 serves the browser at `/`. A local Chromium check at 375 px and 1280 px exercised keyboard submission, a provider failure and retry, uploads, document switching during a pending answer, abstention, and failed processing and retry using simulated API responses. The full pytest suite passed 83 tests with 4 opt-in checks skipped. The built wheel included all three browser assets and `pip check` reported no broken requirements.
- Phase 7 has a 20-question rubric. The expected source ranked first in all 16 supported cases on both textbook indexes. All four requested figure crops rendered after rebuilding into `data/phase-7`. Python accepted both house price proposals and rejected the table and gradient-descent formulas. The two opt-in retrieval tests passed with cached models. [Test report](TEST_REPORT.md)

## Current handoff

**Phase 6 is implemented and verified locally. Phase 7 is in progress.** The [browser setup](README.md#run-the-browser-and-api) covers running the interface. The [test report](TEST_REPORT.md) tracks textbook results, the remaining live evaluation and upload checks, and the demo sequence.

The first recorded live textbook run scored 13/20. Two supported calculations incorrectly abstained, one returned HTTP 502, and all four out-of-scope requests returned HTTP 503. The [test report](TEST_REPORT.md#live-run-results) records each result separately from the local retrieval and calculator checks.

The [targeted retry](TEST_REPORT.md#targeted-live-retry) passed all four out-of-scope cases with explicit abstentions and empty sources. The three calculation failures repeated. Across both runs, 17 of the 20 distinct questions passed at least once.

The [Phase 4 checklist](docs/superpowers/plans/2026-12-11-phase-4.md) records the live Gemini calculation check. Its live conflicting-document, abstention, and false-premise checks remain open. The parser defaults to English OCR. OCR accuracy beyond the checked synthetic page still needs evaluation.

## Development roadmap

| Phase | Status | Deliverable and exit check |
| --- | --- | --- |
| 0 · Project setup | Complete | Initialized local Git, isolated Python dependencies, protected secrets and local data, and verified setup from a clean environment. |
| 1 · Shared PDF ingestion | Complete | Parsed the textbook and a differently formatted PDF through the same entry point. Verified physical page metadata, unnumbered content, OCR, and blank-page coverage. |
| 2 · Structured content | Complete | Verified local table repairs and formula meaning on the benchmark excerpts. Confirmed a correct live Gemini description and a cache hit on physical page 33. |
| 3 · Retrieval | Complete | Verified independent FAISS and BM25 retrieval on textbook questions and conflicting facts across two PDFs. |
| 4 · Answers | In progress | Use LangChain and Gemini with validated evidence IDs. Check citations, Python calculations, false premises, and abstention. |
| 5 · FastAPI and uploads | Complete | Verified upload, processing status, access isolation, and document selection with a focused API check. Question-only requests still used the textbook after uploads. |
| 6 · Browser interface | Complete | Verified the browser workflow with simulated API responses and covered the real API contract in pytest. [Frontend design](FRONTEND_ARCHITECTURE.md) |
| 7 · Evaluation and delivery | In progress | Recorded the first live textbook score and verified live out-of-scope abstention in the retry. Three live calculation failures, expanded upload evaluation and submission remain open. [Test report](TEST_REPORT.md) |

Use the [focused verification rules](AGENTS.md#verify-the-change) in every phase. At each handoff, record completed checks, unresolved issues, and the next task here. Keep the detailed checklist in the phase plan.
