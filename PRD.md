# NidusLab PDF chatbot

## Goal

Users can upload a PDF, see when processing finishes, select it, and ask questions grounded exclusively in that document. Each answer links its evidence to physical PDF pages. The default document for the NidusLab assignment is the 48-page *Machine Learning Essentials* textbook. A question-only request always uses that textbook, even after someone uploads another file.

## Release requirements

| Capability | Acceptance criteria |
| --- | --- |
| Upload and selection | Accept PDFs through the UI and API. Show processing, ready, and failed states. Let users switch between ready documents and the default textbook. Explain invalid, encrypted, oversized, or unreadable files. |
| Automated ingestion | Process each document using its actual page count and structure. Attempt OCR on scanned pages. Flag unreadable pages and ambiguous elements. For the assignment, check all 48 pages, 15 numbered tables, and 18 numbered figures. |
| Structured evidence | Preserve table headers and cells. Keep captions, labels, and sections where available. Cite the actual page even if headings or captions are absent. Keep formulas and worked examples intact. |
| Searchable figures | Generate and cache searchable descriptions that capture visible labels and relationships. |
| Retrieval | Search only the selected document's indexed chunks. Never mix evidence across uploads. |
| Grounded answers | Return an answer with section, physical PDF page, type, and label. Correct false premises when the retrieved text supports the correction. |
| Calculations | Use the selected PDF's formula or model, perform arithmetic in Python, and show the substitution, result, and units. |
| Abstention | Clearly say when the selected document lacks the answer and return an empty source list. |
| API | Match the required POST /ask contract and handle blank questions, unreadable PDFs, unavailable indexes, and model errors. |
| Evaluation | Run at least 20 questions with expected answers, at least four each for text, tables, figures, calculations, and out-of-scope questions. Report the score and at least three observed mistakes with their causes. |

Run the assignment evaluation exclusively against the textbook. Start with the house-price calculation on page 16, ridge versus lasso on page 18, the loan decision tree on page 33, and algorithm scaling on page 47. Add questions across chapters and grade retrieved evidence, answer correctness, and source accuracy separately.

Evaluate uploads separately. Try a one-page document without headings, a scan, and a document longer than 48 pages. Ask the same question against two PDFs with conflicting facts. Verify source pages and answers follow the selection, including an abstention when only another PDF contains the answer.

## Delivery

The assignment requires the textbook API and evaluation. The expanded product also includes browser upload, document selection, processing status, and cited answers.

Submit a runnable private GitHub repository shared with NidusLab, a repository link, and a 3–5 minute video link. Demonstrate a table, a figure, and a calculation. Include README.md (setup, design decisions, and limitations), ARCHITECTURE.md, TEST_REPORT.md, AI_USAGE.md, and .env.example. The AI usage note covers tools, contributions, one rejected AI idea with its rationale, and one AI mistake with how it was caught.

See the [development roadmap](PROJECT_STATE.md#development-roadmap) for sequencing and current progress.
