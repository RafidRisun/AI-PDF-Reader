# AI usage

## How I used AI

I used OpenAI Codex to help plan the chatbot, break the assignment into phases, and draft the product requirements and architecture. I studied the problem and suggested using LangChain. It became the framework for representing document chunks and orchestrating the answer chain.

I prepared the Markdown files that gave Codex the context for each phase, including the requirements, architecture, project state, and contributor instructions. I worked through the phases in order, directed Codex to write the code, and maintained GitHub branches for the different phases. [Contributor instructions](AGENTS.md) · [Project roadmap](PROJECT_STATE.md#development-roadmap)

## Implementation and testing

Codex wrote most of the application code and automated tests. That included PDF ingestion and OCR, structured evidence extraction, indexing and retrieval, answer generation and citations, the Python calculator, the FastAPI routes, and the browser interface. Codex also helped benchmark Docling, prepare the 20-question rubric, and document the evaluation. [Docling benchmark](DOCLING_BENCHMARK.md) · [Test report](TEST_REPORT.md)

I created the Gemini API key and integrated the project with Gemini. I tested the API through Swagger UI and evaluated the browser interface. I also ran the live textbook evaluation and a targeted retry, which Codex helped grade and record. The initial run scored 13/20. On retry, all four out-of-scope cases correctly abstained, while the three calculation failures repeated. [Live evaluation](TEST_REPORT.md#live-run-results) · [Targeted retry](TEST_REPORT.md#targeted-live-retry)

## Rejected approach and corrected mistake

- **Rejected approach.** An early Codex implementation accepted a table header repair even when the body values conflicted. We dropped that approach because it could silently change the evidence used in an answer. The repair now checks the body values, and a regression test covers conflicting values. [Phase 2 checklist](docs/superpowers/plans/2026-12-11-phase-2.md)
- **Corrected mistake.** Codex's first ingestion coverage check could count a linked caption on the figure's page even when the caption appeared on another page. Reviewing a cross-page case exposed the mistake. A regression test now verifies that the caption counts as readable text on its own physical page. [Phase 1 checklist](docs/superpowers/plans/2026-12-11-phase-1.md)
