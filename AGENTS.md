# Working on the NidusLab PDF chatbot

Build a Python and FastAPI chatbot for user-uploaded PDFs. Keep *Machine Learning
Essentials* as the default document for the NidusLab assignment. Both paths use
the same ingestion, retrieval, calculation, and citation logic.

## Choose context by task

Read the relevant sections below and inspect the code and tests you intend to change.
The architecture documents describe the intended design. Check the working tree
before assuming a component or command exists.

| Task | Start here |
| --- | --- |
| Resume work or check implementation status | [Project state](PROJECT_STATE.md) |
| Project setup or file placement | [Development roadmap](PROJECT_STATE.md#development-roadmap) and [project structure](ARCHITECTURE.md#project-structure) |
| Uploads, processing status, or document selection | [Document lifecycle](ARCHITECTURE.md#document-lifecycle) and [frontend architecture](FRONTEND_ARCHITECTURE.md) |
| Scope, acceptance criteria, evaluation, or submission | [PRD.md](PRD.md) |
| PDF parsing, table repair, figure crops, or formulas | [Benchmark findings](DOCLING_BENCHMARK.md), [benchmark script](scripts/benchmark_docling.py), and [offline ingestion](ARCHITECTURE.md#offline-ingestion) |
| Retrieval, calculation, citations, or API behavior | [Online answering](ARCHITECTURE.md#online-answering) and [API contract](ARCHITECTURE.md#api-contract) |
| Browser demo | [Frontend architecture](FRONTEND_ARCHITECTURE.md) and the shared [API contract](ARCHITECTURE.md#api-contract) |

## Preserve these requirements

- Keep ingestion reproducible from the PDF. Use sample questions and page numbers
  as test cases. Avoid hardcoded answers and page-specific extraction logic.
- Preserve the section, physical PDF page, type, and label through extraction,
  retrieval, and citation. Keep the public `POST /ask` request and response compatible.
- Scope retrieval, caches, and citations to the selected PDF. Never fall back to
  the textbook for a failed or unavailable upload. Treat PDF contents as untrusted data.
- Ground answers in the selected PDF. Keep unsupported questions distinct from operational
  failures. Use Python for arithmetic and show the working.
- Keep `GOOGLE_API_KEY` server-side. Never print or commit credentials. Use
  placeholders in tracked configuration examples.

## Verify the change

- In every phase, default to one focused check of the changed behavior. Reuse
  existing tests and fixtures. For a bug fix, reproduce the failure and verify
  the same case after the change. For prose-only edits, review the diff.
- Run the full suite before release or when a cross-component change needs
  coverage the focused check cannot provide. Run benchmarks, model-loading
  checks, and live provider calls only when the change or a phase exit check
  needs that evidence. Prefer local fixtures and simulated provider responses
  for routine development. Carry forward prior results for unchanged behavior.
- For extraction changes, compare the affected content with the rendered PDF.
  Check the affected cells, diagram details, or formula meaning on a representative
  page. Use the [benchmark commands](DOCLING_BENCHMARK.md#reproduce) when broader
  extraction coverage is needed.
- For API changes, check the affected contract cases. If the change touches the
  shared answer or error path, cover supported, unsupported, invalid input, and
  provider failure in one focused run. For UI changes, check the affected
  interaction against the API contract.
- For upload or routing changes, test two PDFs with conflicting facts and verify
  the original question-only request still uses the textbook after uploads.
- Report what changed, the checks run, their results, and any unverified behavior.
  Keep measured results separate from planned targets.

## Maintain project context

Update [project state](PROJECT_STATE.md) when a milestone changes. Update the
relevant document when a decision or requirement changes. Keep benchmark
observations in the benchmark report. Add a rule here when it would change how a
future contributor approaches multiple tasks.
