# Test report

Phase 7 began with a 20-question textbook rubric. Four cases cover each of text, tables, figures, calculations, and abstention. The prompts, expected answers, and applicable source pages, types, and labels are in [the rubric](scripts/textbook_questions.json). TXT4 tests a false premise about k-means.

## Textbook evaluation

| Measure | Observed result |
| --- | --- |
| Expected source metadata in the first five hybrid results | 16/16 supported cases ranked first on both the saved and rebuilt textbook indexes. |
| Figure crop selection and rendering | 0/4 on the saved index and 4/4 on the rebuilt index. |
| Python calculation using manually supplied, verbatim formula proposals | The baseline passed both house-price cases. After calculator changes, separate local checks also passed precision (0.75) and gradient descent (5) using textbook excerpts. |
| Initial live Gemini evaluation through `POST /ask` | **13/20 correct**. Two supported questions incorrectly abstained and five requests returned API errors. |
| Targeted live retry | **4/7 correct**. All four out-of-scope questions correctly abstained with empty sources. The three calculation failures repeated. |

The saved index held 162 chunks across 48 physical pages. The Phase 7 rebuild held 173 chunks and stored crop coordinates for 24 figure chunks. The current local default index also includes the section corrections for Figures 3.4.1 and 5.3.1. All 18 numbered figure crops rendered, and the expected source still ranked first for all 16 supported questions. Retrieval ranks measure a metadata match on physical page, type, and label where specified. Prior live checks for the 220-thousand-dollar house price and a Figure 7.1.1 description are recorded in the [project state](PROJECT_STATE.md#verified).

### Live run results

The recorded run sent all 20 rubric questions to the local API with Gemini configured. A supported answer passed when its content matched the question and it cited the expected physical page, source type, and label where applicable. An out-of-scope answer required an explicit abstention with empty sources. All 13 correct answers had matching citation metadata. Five API errors counted as unsuccessful requests in the end-to-end score and are identified separately below.

| Category | Correct |
| --- | ---: |
| Text | 4/4 |
| Tables | 4/4 |
| Figures | 4/4 |
| Calculations | 1/4 |
| Out of scope | 0/4 |
| **Total** | **13/20** |

| Case | HTTP | Observed result |
| --- | ---: | --- |
| TXT1 | 200 | Correct. Parameters are learned from training data. Hyperparameters are selected using validation data. PDF p. 8. |
| TXT2 | 200 | Correct. About 70% of cases assigned 70% probability should be positive. PDF p. 21. |
| TXT3 | 200 | Correct. Scaling prevents income from dominating the distance through its numeric range. PDF p. 30. |
| TXT4 | 200 | Corrected the false premise. K-means can reach a local optimum, and initialization matters. PDF p. 43. |
| TAB1 | 200 | Correct distinction between ridge and lasso. The answer could be more precise by saying lasso *can* set coefficients to zero. Table 3.5.1, PDF p. 18. |
| TAB2 | 200 | Correctly listed all six entries that scale to big data. The question asked for the entries that scale. Table A.1.1, PDF p. 47. |
| TAB3 | 200 | Correct. False positive, then true negative. Table 5.3.1, PDF p. 25. |
| TAB4 | 200 | Correct. Hamming distance counts positions that differ. Table 6.1.1, PDF p. 30. |
| FIG1 | 200 | Correct. A debt ratio of 0.5 exceeds the 0.45 threshold on the above-40k branch, so the loan is rejected. Figure 7.1.1, PDF p. 33. |
| FIG2 | 200 | Correct. Left 0.1, right 0.6, and the right trajectory zig-zags. Figure 2.3.1, PDF p. 13. |
| FIG3 | 200 | Correct. Three inputs, four units per hidden layer, and two outputs. Figure 8.1.1, PDF p. 39. |
| FIG4 | 200 | Correct. About 20 components retain 90% of the variation. Figure 9.3.1, PDF p. 45. |
| CAL1 | 200 | Incorrect abstention. The expected result was 220 thousand dollars. |
| CAL2 | 200 | Correct. Showed the formula, substitution, and result of 182.5 thousand dollars. PDF p. 16. |
| CAL3 | 200 | Incorrect abstention. The expected precision was 0.75 (75%). |
| CAL4 | 502 | Operational failure. The API reported that the provider returned an unusable response. |
| OOS1 | 503 | Operational failure. Gemini was temporarily unavailable. |
| OOS2 | 503 | Operational failure. Gemini was temporarily unavailable. |
| OOS3 | 503 | Operational failure. Gemini was temporarily unavailable. |
| OOS4 | 503 | Operational failure. Gemini was temporarily unavailable. |

The terminal output did not include the model's calculation proposals or upstream diagnostics. The causes of the live CAL1 and CAL3 abstentions and the five API errors remain unconfirmed. The four HTTP 503 responses prevented grading out-of-scope abstention on the initial run.

### Targeted live retry

The retry repeated the seven unsuccessful questions from the initial run. **Four passed.** All four out-of-scope questions returned HTTP 200, explicitly abstained, and returned `sources: []`.

| Case | HTTP | Observed result |
| --- | ---: | --- |
| CAL1 | 200 | Incorrectly abstained with empty sources again. The expected price was $220,000. |
| CAL3 | 200 | Incorrectly abstained with empty sources again. The expected precision was 0.75 (75%). |
| CAL4 | 502 | The API again reported an unusable provider response. |
| OOS1 | 200 | Correctly abstained with empty sources. |
| OOS2 | 200 | Correctly abstained with empty sources. |
| OOS3 | 200 | Correctly abstained with empty sources. |
| OOS4 | 200 | Correctly abstained with empty sources. |

Across the initial run and the targeted retry, **17 of the 20 distinct questions passed at least once**. The initial full-run score remains **13/20**.

### Observed failures

- The saved index retrieved Figure 7.1.1 for FIG1 but supplied no coordinates for rendering the loan tree. The caption alone cannot resolve the requested branch. The same metadata gap affected the other three figure cases. All four crops rendered after rebuilding.
- In the baseline, CAL3 retrieved Table 5.3.2, but the calculator rejected the precision expression inside the Markdown row. The calculator now accepts a verified complete row and returns 0.75 in a local check. The live run still abstained.
- In the baseline, CAL4 retrieved Equation 2.3.1, but the calculator rejected the multiword variables, multiplication sign, and trailing equation number. The calculator now evaluates the extracted equation to 5 in a local check. The live run returned HTTP 502.

### Reproduce and grade

Run local retrieval with the configured index, or render its crops using the matching textbook PDF. The final command runs through the local API with Gemini configured and may send retrieved excerpts and figure crops to Gemini.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py scripts/evaluate_textbook.py
& $py scripts/evaluate_textbook.py --pdf data/Machine_Learning_Essentials.pdf
& $py scripts/evaluate_textbook.py --api-port 8000
```

On a fresh checkout, build the textbook index and configure its PDF path using the [README](README.md#run-the-browser-and-api).

Add `--evidence` to the local retrieval command to inspect the retrieved context. For each supported case, record whether that context contains enough evidence, whether the answer matches the rubric, and whether its citations support it with the correct physical page, type, and label. Grade calculations on the working, result, and units when applicable. For an out-of-scope case, require an explicit abstention and empty sources. Record HTTP failures as operational failures. Report the end-to-end score out of 20 separately from the supported-case retrieval and citation scores.

## Upload and browser evaluation

The Chromium browser check used simulated API responses at viewport widths of 375 px and 1280 px. It covered no horizontal overflow, keyboard submission, a provider failure with question-preserving retry, two ready uploads, processing warnings, recovery from a failed status request, failed processing with retry, stale responses after switching documents, abstention, and a question-only request after switching back to the textbook. The full local Python suite passed 83 tests with 4 opt-in checks skipped. The wheel contained all three browser assets and `pip check` passed.

The chat update passed a focused Chromium check at both widths with simulated responses. It covered Enter and Shift+Enter, multiple turns with separate citations, inline retry, and restoring a document's transcript and draft after switching. The FastAPI browser asset test passed separately.

The Phase 5 API test used two synthetic PDFs containing conflicting deadlines on different physical pages. It verified upload access isolation, HTTP errors, and that omitting the document ID selects the textbook after uploads. Extraction and Gemini responses were simulated. The two opt-in retrieval tests also passed during Phase 7 using cached Docling and BGE models. They verified conflicting deadlines with real PDF ingestion and retrieval, and Python's page 16 textbook calculation using a simulated proposal. A prior ingestion check covered a scanned page. [Project state](PROJECT_STATE.md#verified)

The release upload pass still needs a no-heading PDF, a scan and a PDF longer than 48 pages through the browser with real ingestion, plus an abstention on a fact found only in a different upload.

## Delivery prep

- **0:00–0:40** Start the local service and show the selected textbook.
- **0:40–1:25** Ask the big-data scaling question and compare the cited table with physical page 47.
- **1:25–2:10** Trace the requested loan-tree branch and compare the result with physical page 33.
- **2:10–2:55** Ask for the fitted house price and show the Python working and physical page 16.
- **2:55–3:45** Upload a short PDF, wait for it to become ready, ask a question, then switch back to the textbook.

Repository visibility and NidusLab access, the recorded video, and the submission links remain pending.
