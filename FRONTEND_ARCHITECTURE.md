# Frontend architecture

The proposed interface uses responsive HTML, CSS, and vanilla JavaScript served by FastAPI. Keep the selected document visible beside the question form. Start with *Machine Learning Essentials* selected.

## Page behavior

| Component | Behavior |
| --- | --- |
| PDF upload | Send the selected PDF as multipart field `file` to `POST /documents` for local processing. |
| Processing status | Poll `GET /documents/{document_id}` until ready or failed. Display warnings, support retry, and stop polling when the page closes. |
| Document selector | List the textbook and this session's uploads by name and status. Allow questions only for ready selections. Clear previous results on selection changes and discard stale responses. |
| Question form | Provide a labeled multiline field and an Ask button. Trim input and block empty submissions. Explain that asking may send retrieved excerpts and one relevant figure crop to Gemini. |
| Example questions | Show the assignment examples only for the textbook. Selecting an example fills the editable field. |
| Loading | Announce progress through an accessible status region and prevent duplicate submissions while a request is in flight. |
| Answer | Render answer text and calculation working with readable line breaks. Display the API's abstention message when evidence is unavailable. |
| Sources | List section, PDF page, type, and label when present. |
| Errors | Show actionable messages for invalid input, missing index, provider problems, and network failures. Preserve the input and allow retry. |

~~~mermaid
flowchart LR
    Upload[Upload PDF] --> Status[Processing status]
    Status --> Ready[Ready document]
    Default[Default textbook] --> Form[Question form]
    Ready --> Form
    Form --> Request[POST /ask]
    Request --> Result[Render answer and sources]
    Request --> Error[Show error and allow retry]
~~~

## Files

| Path | Responsibility |
| --- | --- |
| app/static/index.html | Semantic form, status, answer, and sources |
| app/static/styles.css | Responsive layout, visible keyboard focus, and readable answer formatting |
| app/static/app.js | Form state, fetch, text rendering, and errors |
| app/main.py | Serve the page and assets alongside the API |

Include `document_id` in question requests for an upload. Omit it for the default textbook. Follow the [backend contract](ARCHITECTURE.md#document-lifecycle). Render filenames and model output using DOM text nodes. Keep the Gemini key in the backend environment. Keep document IDs and question state in the page session. Always display the physical page and omit empty label or section fields.

## Demo checks

Use the keyboard to submit a question and verify focus, validation, and loading announcements. Try table, figure, calculation, and out-of-scope questions at narrow and wide widths. Simulate a failed request and confirm retry preserves the question.

Upload two PDFs, switch documents during a pending answer, and confirm the result belongs to the visible selection. Try a failed upload and verify the browser never submits its question against the textbook.
