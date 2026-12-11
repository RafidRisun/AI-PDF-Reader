# Frontend architecture

FastAPI serves the responsive HTML, CSS, and vanilla JavaScript chat at `/`. The selected document appears beside the chat on wide screens and above it on narrow screens. The page starts with *Machine Learning Essentials* selected.

## Page behavior

| Component | Behavior |
| --- | --- |
| PDF upload | Send the selected PDF as multipart field `file` to `POST /documents` for local processing. |
| Processing status | Poll `GET /documents/{document_id}` until ready or failed. Display warnings, support retry, and stop polling when the page closes. |
| Document selector | List the textbook and this session's uploads by name and status. Show the selected document's conversation and draft. Allow questions only for ready selections and discard stale responses. |
| Composer | Provide a labeled multiline field and a Send button. Enter sends and Shift+Enter adds a line break. Trim input and block empty submissions. Explain that asking may send retrieved excerpts and one relevant figure crop to Gemini. |
| Example questions | Show the assignment examples in the empty textbook chat. Selecting an example fills the editable field. |
| Loading | Announce progress through an accessible status region and prevent duplicate submissions while a request is in flight. |
| Answer | Append each question and its reply to the conversation. Render answer text and calculation working with readable line breaks. Display the API's abstention message when evidence is unavailable. |
| Sources | Attach an expandable list to each reply with section, PDF page, type, and label when present. |
| Errors | Show actionable messages for invalid input, missing index, provider problems, and network failures. Keep the submitted question in the conversation and allow retry in place. |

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

The browser keeps upload entries, separate transcripts, and separate drafts in the open tab. Each pending upload has one in-flight status poll at a time. If a poll fails, the user can resume it, and if processing fails, the page retains the original file for retry. Switching documents aborts a pending answer and leaves its turn available to retry in its original conversation. The active request identity guards rendering if a response arrives after a selection change. Each request sends only the current question and the selected upload ID when applicable.

## Demo checks

Use Enter to submit a question and Shift+Enter to insert a line break. Verify focus, validation, loading announcements, and citations for multiple replies. Try table, figure, calculation, and out-of-scope questions at narrow and wide widths. Simulate a failed request and confirm retry updates the same turn.

Upload two PDFs, switch documents during a pending answer, and confirm the result belongs to the visible selection. Try a failed upload and verify the browser never submits its question against the textbook.
