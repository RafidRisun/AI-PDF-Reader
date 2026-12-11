# Project state

## Current scope

The [PRD](PRD.md) covers both the NidusLab textbook evaluation and uploads of other PDFs. Each question uses one document. The default textbook remains available through the original question-only API.

## Verified

- The [Docling benchmark](DOCLING_BENCHMARK.md) ran on the 48-page textbook. It found all numbered table and figure captions. Several grids and enriched equations need validation.
- The [benchmark script](scripts/benchmark_docling.py) measures extraction on a local PDF. Its numbered-caption check is specific to documents with matching numbering conventions.
- Phase 0 initialized Git in the project folder. `git check-ignore -v` matched local dotenv files, both virtual environments, caches, build artifacts, PDFs, and generated data. `git status --short --untracked-files=all` showed only project files, including the trackable `.env.example`.
- On Windows with Python 3.12.14, a fresh `.venv-check` installed all 13 pins using `pip install -r requirements.lock` and installed the package with `pip install --no-deps -e .`. `pip check` reported no broken requirements, and `python -m pytest -q` passed all 9 tests without a PDF, `.env`, or `GOOGLE_API_KEY`. An isolated import confirmed the installed package and default settings, and `pip freeze --exclude-editable` matched the lock.
- A pip dry run resolved the direct benchmark pins `docling==2.158.0` and `pypdf==7.3.1`. Phase 0 did not install the benchmark dependency tree or rerun extraction.

## Current handoff

**Phase 0 is complete. Phase 1 is next.** Use the [README](README.md#local-setup) to reproduce the environment, the [Phase 0 checklist](docs/superpowers/plans/2026-12-11-phase-0.md) for verification details, and the [project structure](ARCHITECTURE.md#project-structure) for file placement. The Windows Store `python` alias failed on the verification machine. The bundled Python 3.12.14 executable worked when called by its full path. The sandbox required network approval for pip downloads.

Phase 1 starts with the [offline ingestion design](ARCHITECTURE.md#offline-ingestion) and the [benchmark findings](DOCLING_BENCHMARK.md). Exercise the same parsing entry point with the textbook and a differently formatted PDF, then verify physical page metadata, unnumbered content, and OCR on a scan. General PDF support and Gemini integration still need verification.

## Development roadmap

| Phase | Status | Deliverable and exit check |
| --- | --- | --- |
| 0 · Project setup | Complete | Initialized local Git, isolated Python dependencies, protected secrets and local data, and verified setup from a clean environment. |
| 1 · Shared PDF ingestion | Next | Parse the textbook and a differently formatted PDF through the same entry point. Preserve page metadata and unnumbered content. Test OCR on a scan and report unreadable pages. |
| 2 · Structured content | Planned | Validate table rows, generate cached figure descriptions, and check formula meaning against the benchmark failures. Confirm the same logic works on unfamiliar layouts. |
| 3 · Retrieval | Planned | Chunk and index each document independently. Verify FAISS and BM25 retrieval on known questions and conflicting facts across two PDFs. |
| 4 · Answers | Planned | Use LangChain and Gemini with validated evidence IDs. Check citations, Python calculations, false premises, and abstention. |
| 5 · FastAPI and uploads | Planned | Test upload, processing status, access isolation, and document selection. Confirm question-only requests still use the textbook after uploads. |
| 6 · Browser interface | Planned | Upload and switch documents, inspect sources, and verify retries and stale response handling against the [frontend design](FRONTEND_ARCHITECTURE.md). |
| 7 · Evaluation and delivery | Planned | Run the [PRD evaluation](PRD.md#release-requirements), document measured results and failures, verify setup, and prepare the private repository and demo video. |

Run relevant checks throughout development. At each handoff, record completed checks, unresolved issues, and the next task here. Keep the detailed checklist in the phase plan.
