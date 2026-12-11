"use strict";

const byId = id => document.getElementById(id);
const documentSelect = byId("document");
const documentStatus = byId("document-status");
const warnings = byId("warnings");
const retryProcessing = byId("retry-processing");
const retryStatus = byId("retry-status");
const fileInput = byId("pdf");
const uploadButton = byId("upload-button");
const uploadStatus = byId("upload-status");
const question = byId("question");
const questionForm = byId("question-form");
const askButton = byId("ask-button");
const askStatus = byId("ask-status");
const chatDocument = byId("chat-document");
const chatScroll = byId("chat-scroll");
const transcript = byId("transcript");
const turnTemplate = byId("turn-template");
const welcome = byId("welcome");
const welcomeMessage = byId("welcome-message");
const examples = byId("examples");

const documents = new Map();
const polls = new Map();
const conversations = new Map();
let visibleDocumentId = documentSelect.value;
let activeAnswer;
let activeUpload;
let selectionRevision = 0;
let pageHidden = false;

function announce(element, message, isError = false) {
  if (element.textContent !== message) element.textContent = message;
  element.classList.toggle("error", isError);
}

async function request(path, options, fallback) {
  let response;
  try {
    response = await fetch(path, { cache: "no-store", ...options });
  } catch (error) {
    if (options.signal.aborted) throw error;
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    let message = typeof data?.detail === "string" ? data.detail : fallback;
    if (response.status === 413) message = "The PDF exceeds the upload limit. Choose a smaller PDF.";
    throw new Error(message);
  }
  return data;
}

function refreshControls() {
  const selected = documents.get(documentSelect.value);
  const askingDisabled = Boolean(activeAnswer) || (Boolean(selected) && selected.status !== "ready");
  askButton.disabled = askingDisabled;
  for (const retry of transcript.querySelectorAll(".retry-answer:not([hidden])")) {
    retry.disabled = askingDisabled;
  }
  uploadButton.disabled = fileInput.disabled = Boolean(activeUpload);
  retryProcessing.disabled = Boolean(activeUpload);
}

function conversationFor(id) {
  if (!conversations.has(id)) {
    const list = document.createElement("ol");
    list.className = "thread";
    list.setAttribute("role", "list");
    conversations.set(id, { list, draft: "" });
  }
  return conversations.get(id);
}

function refreshSelection() {
  const selected = documents.get(documentSelect.value);
  const message = selected?.pollError || selected?.error || {
    ready: "Ready to ask",
    processing: "Extracting and indexing the PDF…",
    failed: "Processing failed. Upload a readable PDF and try again.",
  }[selected?.status ?? "ready"];
  announce(documentStatus, message, Boolean(selected?.pollError) || selected?.status === "failed");
  warnings.replaceChildren();
  for (const warning of selected?.warnings ?? []) {
    const item = document.createElement("li");
    const page = warning.page ? `PDF page ${warning.page} · ` : "";
    item.textContent = page + warning.code.replaceAll("_", " ");
    warnings.append(item);
  }
  warnings.hidden = !warnings.childElementCount;
  retryProcessing.hidden = selected?.status !== "failed" || !selected.file;
  retryStatus.hidden = !selected?.pollError;
  chatDocument.textContent = selected?.filename ?? "Machine Learning Essentials";
  welcomeMessage.textContent = selected?.status === "processing"
    ? "You can send a question when the PDF is ready."
    : selected?.status === "failed"
      ? "Retry processing or select a ready PDF to start chatting."
      : "Ask about the selected document and see which PDF pages support the answer.";
  examples.hidden = Boolean(selected);
  refreshControls();
}

function showConversation() {
  const { list } = conversationFor(visibleDocumentId);
  if (list.parentElement !== transcript) transcript.replaceChildren(list);
  welcome.hidden = Boolean(list.childElementCount);
  transcript.hidden = !welcome.hidden;
  chatScroll.scrollTop = chatScroll.scrollHeight;
}

function interruptAnswer() {
  if (!activeAnswer) return;
  const { controller, turn } = activeAnswer;
  activeAnswer = undefined;
  controller.abort();
  showReplyError(turn, "The request was interrupted. You can retry this question.");
  refreshControls();
}

function selectionChanged() {
  selectionRevision += 1;
  interruptAnswer();
  conversationFor(visibleDocumentId).draft = question.value;
  visibleDocumentId = documentSelect.value;
  question.value = conversationFor(visibleDocumentId).draft;
  announce(askStatus, "");
  showConversation();
  refreshSelection();
}

function updateDocument(data, file) {
  const id = data.document_id;
  let record = documents.get(id);
  if (!record) {
    const option = document.createElement("option");
    option.value = id;
    documentSelect.append(option);
    record = { option, file };
    documents.set(id, record);
  }
  Object.assign(record, data, { pollError: "" });
  if (data.status === "ready") delete record.file;
  record.option.textContent = `${data.filename} · ${data.status[0].toUpperCase() + data.status.slice(1)}`;
  refreshSelection();
}

function trackStatus(id) {
  if (pageHidden || polls.has(id)) return;
  const record = documents.get(id);
  record.pollError = "";
  refreshSelection();
  const poll = { controller: new AbortController(), timer: undefined };
  polls.set(id, poll);
  const { signal } = poll.controller;
  async function checkStatus() {
    try {
      const data = await request(`/documents/${encodeURIComponent(id)}`, { signal }, "Status check failed.");
      if (signal.aborted) return;
      updateDocument(data);
      if (data.status === "processing") {
        poll.timer = setTimeout(checkStatus, 1200);
      } else {
        polls.delete(id);
      }
    } catch (error) {
      if (signal.aborted) return;
      polls.delete(id);
      record.pollError = `${error.message} Check the upload status again or re-upload the PDF.`;
      refreshSelection();
    }
  }
  checkStatus();
}

async function upload(file) {
  if (activeUpload || !file) return;
  const controller = new AbortController();
  const revision = selectionRevision;
  activeUpload = controller;
  refreshControls();
  announce(uploadStatus, "Uploading PDF…");
  const body = new FormData();
  body.append("file", file);
  try {
    const data = await request("/documents", { method: "POST", body, signal: controller.signal },
      "Could not upload this PDF. Try uploading it again.");
    if (controller.signal.aborted) return;
    updateDocument(data, file);
    if (revision === selectionRevision) {
      documentSelect.value = data.document_id;
      selectionChanged();
    }
    if (fileInput.files[0] === file) fileInput.value = "";
    announce(uploadStatus, `${data.filename} added. See its status in the document selector.`);
    if (data.status === "processing") trackStatus(data.document_id);
  } catch (error) {
    if (!controller.signal.aborted) announce(uploadStatus, error.message, true);
  } finally {
    if (activeUpload === controller) {
      activeUpload = undefined;
      refreshControls();
    }
  }
}

function makeTurn(text, id) {
  const row = turnTemplate.content.firstElementChild.cloneNode(true);
  row.querySelector(".question-text").textContent = text;
  const reply = row.querySelector(".reply-text");
  const sources = row.querySelector(".message-sources");
  const retry = row.querySelector(".retry-answer");
  const message = row.querySelector(".message-assistant");
  const turn = { reply, sources, retry, message };
  retry.addEventListener("click", () => {
    if (!canAsk(id)) return;
    question.focus({ preventScroll: true });
    sendQuestion(text, id, turn);
  });
  conversationFor(id).list.append(row);
  showConversation();
  return turn;
}

function showReplyError(turn, message) {
  turn.reply.classList.remove("pending");
  announce(turn.reply, message, true);
  turn.retry.hidden = false;
}

function showAnswer(turn, data) {
  turn.reply.classList.remove("pending");
  announce(turn.reply, data.answer);
  const sources = turn.sources.querySelector("ul");
  for (const source of data.sources) {
    const item = document.createElement("li");
    item.textContent = [`PDF page ${source.page}`, source.type, source.label, source.section].filter(Boolean).join(" · ");
    sources.append(item);
  }
  turn.sources.hidden = !sources.childElementCount;
  announce(askStatus, sources.childElementCount ? "Answer and sources ready." : "No supporting sources found.");
}

documentSelect.addEventListener("change", selectionChanged);
byId("upload-form").addEventListener("submit", event => {
  event.preventDefault();
  upload(fileInput.files[0]);
});
retryProcessing.addEventListener("click", () => upload(documents.get(documentSelect.value)?.file));
retryStatus.addEventListener("click", () => trackStatus(documentSelect.value));
for (const button of examples.querySelectorAll("button")) {
  button.addEventListener("click", () => {
    question.value = button.textContent.trim();
    question.focus();
  });
}

function canAsk(id) {
  return id === visibleDocumentId && !activeAnswer && (!id || documents.get(id)?.status === "ready");
}

function revealReply(turn, block) {
  chatScroll.style.setProperty("--composer-clearance", `${questionForm.offsetHeight + 8}px`);
  turn.message.scrollIntoView({ block });
}

async function sendQuestion(text, selectedId, turn) {
  const payload = { question: text };
  if (selectedId) payload.document_id = selectedId;
  const controller = new AbortController();
  const current = { controller, turn };
  activeAnswer = current;
  turn.retry.hidden = true;
  refreshControls();
  const pending = "Looking for evidence in the selected PDF…";
  turn.reply.classList.add("pending");
  announce(turn.reply, pending);
  announce(askStatus, pending);
  revealReply(turn, "nearest");
  const pagePosition = window.scrollY;
  const chatPosition = chatScroll.scrollTop;
  const followReply = () => window.scrollY === pagePosition && chatScroll.scrollTop === chatPosition;
  const scrollToReply = () => {
    const available = Math.min(window.innerHeight, chatScroll.clientHeight);
    revealReply(turn, turn.message.offsetHeight > available / 2 ? "start" : "end");
  };
  try {
    const data = await request("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    }, "Could not get an answer. Try asking again.");
    if (activeAnswer === current) {
      const follow = followReply();
      showAnswer(turn, data);
      if (follow) scrollToReply();
    }
  } catch (error) {
    if (activeAnswer === current) {
      const follow = followReply();
      const hint = error.message === "The selected document index is unavailable."
        ? (selectedId ? " Re-upload the PDF to rebuild its index." : " Follow the README to build the textbook index.")
        : "";
      showReplyError(turn, error.message + hint);
      announce(askStatus, "The answer request failed. Retry it in the conversation.", true);
      if (follow) scrollToReply();
    }
  } finally {
    if (activeAnswer === current) {
      activeAnswer = undefined;
      refreshControls();
    }
  }
}

questionForm.addEventListener("submit", event => {
  event.preventDefault();
  const id = visibleDocumentId;
  if (!canAsk(id)) return;
  const text = question.value.trim();
  if (!text) {
    announce(askStatus, "Enter a question about the selected PDF.", true);
    question.focus();
    return;
  }
  question.value = "";
  question.focus({ preventScroll: true });
  sendQuestion(text, id, makeTurn(text, id));
});

question.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    questionForm.requestSubmit();
  }
});

window.addEventListener("pagehide", () => {
  pageHidden = true;
  for (const { timer, controller } of polls.values()) {
    clearTimeout(timer);
    controller.abort();
  }
  polls.clear();
  if (activeAnswer) {
    interruptAnswer();
    announce(askStatus, "The answer request was interrupted. Retry it in the conversation.", true);
  }
  if (activeUpload) {
    activeUpload.abort();
    activeUpload = undefined;
    announce(uploadStatus, "Upload interrupted. Try uploading again.", true);
    refreshControls();
  }
});

window.addEventListener("pageshow", () => {
  if (!pageHidden) return;
  pageHidden = false;
  for (const [id, record] of documents) {
    if (record.status === "processing") trackStatus(id);
  }
});
