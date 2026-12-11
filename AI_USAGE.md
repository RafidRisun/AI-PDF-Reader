# AI usage

## Contributions through Phase 1

- **Planning.** Codex helped draft the product requirements and backend and frontend designs, then recorded the project structure, contributor instructions, roadmap, and Phase 0 checklist.
- **Extraction benchmark.** Codex helped run the Docling baseline and formula-enrichment comparison on *Machine Learning Essentials*, inspect the extracted tables, figure crops, and formulas, and document reproducible commands and observed errors. The benchmark report contains the measured results. [Docling benchmark](DOCLING_BENCHMARK.md)
- **Phase 0.** Codex used PowerShell, Git, Python, pip, and pytest to initialize the local repository, set up package metadata and a development lock, implement and test settings, and document the setup. [Phase 0 checklist](docs/superpowers/plans/2026-12-11-phase-0.md)
- **Phase 1.** Codex implemented the shared local Docling and RapidOCR pipeline, added coverage checks and synthetic PDF tests, and compared extracted evidence with rendered textbook and synthetic pages. A review caught that a linked caption could incorrectly mark a different physical page as readable. A regression test verifies that the caption counts on its own page. [Phase 1 checklist](docs/superpowers/plans/2026-12-11-phase-1.md)

## To complete for assignment delivery

The project author can add an AI suggestion they rejected and why, plus an AI mistake they observed and how they caught it. See the [delivery requirements](PRD.md#delivery).
