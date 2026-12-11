# Docling extraction benchmark

## Reference and method

The input is the 48-page `Machine_Learning_Essentials.pdf` supplied with the assignment. All page references are physical PDF pages. A separate native-text pass provides an inventory of 15 numbered table captions, 18 numbered figure captions, and four numbered display equations. The four equation numbers provide a test set for display math. Inline formulas and worked examples need separate checks.

Input SHA-256 is `0ad5b52fa4b2788ce6e1d288882eab3b000ba5b307be7e7d0881de3834ab954e`.

The benchmark runs Docling's standard PDF pipeline on CPU with OCR disabled, accurate table reconstruction, and picture crops rendered at 2× scale. The baseline uses the full book. A second run enables formula enrichment on pages 11–20, covering all four numbered equations. The benchmark uses public model weights and local inference. It requires no Gemini calls. [Docling pipeline options](https://docling-project.github.io/docling/reference/pipeline_options/) · [Formula enrichment](https://docling-project.github.io/docling/usage/enrichments/)

| Content | What counts as useful extraction |
| --- | --- |
| Tables | A structured grid with headers, complete cells, correct alignment, and a reliable caption link. Inspect the ridge/lasso comparison on page 18 and the algorithm guide on page 47. |
| Figures | A crop containing the complete graphic, matched to its numbered caption. Inspect the loan tree on page 33 for legible branch labels, thresholds, connectors, and outcomes. A crop and caption provide inputs for a later searchable description. |
| Formulas | A structured formula retaining the correct mathematical relationships. Check Bayes on page 11, the gradient update on page 13, linear prediction on page 15, and the sigmoid on page 20. Check the inline house-price example on page 16 separately. |

## Full-book baseline

Docling 2.158.0 processed all 48 pages successfully in 330.56 seconds on CPU, including first-run model setup.

| Content | Result |
| --- | --- |
| Tables | 15/15 numbered captions linked on the correct physical pages. Docling returned 17 table objects. The two extras are the table of contents on pages 3 and 4. |
| Figures | 18/18 numbered captions linked on the correct physical pages. Docling rendered all 24 returned picture objects. The six extras are chapter or appendix markers on pages 5, 10, 24, 29, 33, and 47. |
| Display formulas | 4/4 numbered equations detected as formula items. All four normalized text fields were empty in the baseline. Native text retained the relationships for gradient descent and linear prediction, but lost the fraction structure for Bayes and the sigmoid. |
| Inline example | Page 16 retained the house-price example, coefficients, and worked substitution within prose. Preserve the full paragraph and normalize the spacing around units and numbers. |

### Structure and crop checks

- **Page 18, Table 3.5.1** preserved the four columns and all five data rows. In the exact-zero row, ridge remained “no” and lasso remained “yes.”
- **Page 47, Table A.1.1** retained all eight algorithm rows and put “slow” on the right rows for k-nearest neighbours and kernel SVM. It split the “Scales to big data” header, creating a sixth column that was empty in every data row. It also retained some line-break hyphenation.
- **Pages 13, 26, 35, and 40** each collapsed five data rows into one. The raw result cannot reliably pair individual row labels with their values.
- **Page 33, Figure 7.1.1** produced a legible crop with both thresholds, branch connectors, and all four outcomes. The crop for the network diagram on page 39 also retained its labels and connections. The crop review confirms visual extraction. Searchable descriptions are a separate step.

## Formula enrichment

The CodeFormulaV2 run processed pages 11–20 in 356.07 seconds on CPU, including first-run formula model setup. It returned nonempty LaTeX for all four numbered equations. Comparing the expressions with the PDF gave two clean results, one usable fraction with damaged labels, and one malformed result.

| PDF page | Equation | Observed result |
| --- | --- | --- |
| 11 | Bayes' theorem | Correct fraction and conditioning structure. The model dropped the beginning of “hypothesis” in all three occurrences. The native extraction preserved the full word. |
| 13 | Gradient update | Correct subtraction and multiplication with readable variable names. |
| 15 | Linear prediction | Split words into separate letters and introduced invalid commands. The native formula text was readable and preserved the equation. |
| 20 | Sigmoid | Correct fraction with denominator \(1 + e^{-z}\), including the negative exponent. |

The inline house-price example remained a prose paragraph in both runs.

## Ingestion decisions

Use Docling as the primary layout parser. Match numbered captions before indexing and retain table and figure provenance. Pass the captioned figure crops to Gemini for searchable descriptions. Validate table grids against PDF word positions, then retry failed regions using coordinate reconstruction or targeted vision. For equations, preserve native and enriched variants. Use enrichment where it adds two-dimensional structure, cross-check names and operators against native text, and reject malformed output. Keep worked examples together as evidence for Python calculations.

The coverage check spans all numbered tables and figures. Content quality findings come from spot checks of cells, figure crops, and the four numbered equations.

## Phase 1 verification

The shared ingestion entry point used Docling 2.158.0, PyMuPDF 2.2, and RapidOCR with ONNX Runtime on Windows and Python 3.12.14. Both opt-in integration tests passed in 347.47 seconds combined, including first-time model downloads. [Reproduction commands](README.md#pdf-ingestion)

| Input | Observed result |
| --- | --- |
| Assignment textbook | Processed 48/48 physical pages and linked 15/15 numbered tables and 18/18 numbered figures on the correct pages. Retained unnumbered figures. |
| Three-page inventory PDF | Retained the unnumbered table on page 1 with the item–count pairs aligned. Recognized the test phrase from the raster-only second page. Reported `no_text` on blank page 3. |

A separate excerpt check compared extracted items with rendered textbook pages. The raw page 13 formula retained the gradient update and its equation number, and the page 16 prose retained the checked coefficient and worked result. On page 18 the exact-zero row aligned with the ridge and lasso columns. The crop from the page 33 bounds contained both thresholds, all branch connectors, and all four outcomes. The page 47 grid still has six columns, and the kernel SVM row retained its scaling value. Table repair and enriched formula validation are Phase 2 work.

## Phase 2 verification

The shared structured-evidence path was tested against an excerpt of the assignment textbook using the Phase 1 dependencies. Physical page numbers below refer to the original textbook.

| Content | Observed result |
| --- | --- |
| Tables on pages 13, 26, 35, and 40 | Recovered five data rows in each table. On page 40, the wrapped note remained with the tanh row. |
| Tables on pages 18 and 47 | Preserved the page 18 comparison grid. Rebuilt the page 47 heading as “Scales to big data,” with five columns and eight data rows. Kernel SVM retained “slow” in the scaling column. |
| Figure on page 33 | The Phase 2 crop retained both thresholds, the guarantor question, the branches, and all four outcomes. The user's live Gemini response matched the rendered tree. A second call returned the identical description with provider invocation disabled, confirming a cache hit. |
| Formulas on pages 11, 13, 15, and 20 | Rebuilt Bayes’ fraction from native coordinates after CodeFormulaV2 truncated the word “hypothesis.” Selected the native gradient and linear equations and the enriched sigmoid with its negative exponent. Retained both source variants. |

Synthetic tests verified a different ruled-table layout, rejection of unsupported table repairs, preservation of physical figure provenance, and rejection of invalid formula variants. [Phase 2 reproduction instructions](README.md#structured-pdf-evidence)

## Reproduce

From a Python 3.12 environment, install the tested Docling and pypdf versions and run the benchmark script twice. Its report includes package version, elapsed time, candidate objects, linked captions, table cells, figure bounds, crop paths, and formula texts. Model weights download on first use.

~~~powershell
python -m pip install docling==2.158.0 pypdf==7.3.1
python scripts/benchmark_docling.py "$env:USERPROFILE/Downloads/Machine_Learning_Essentials.pdf" "$env:TEMP/niduslab-docling-baseline"
python scripts/benchmark_docling.py "$env:USERPROFILE/Downloads/Machine_Learning_Essentials.pdf" "$env:TEMP/niduslab-docling-formulas" --enrich-formulas --pages 11 20
~~~
