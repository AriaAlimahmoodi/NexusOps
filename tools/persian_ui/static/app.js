const chatSessionId = crypto.randomUUID();
"use strict";

const get = (id) => document.getElementById(id);
let draftId = null;
let reviewId = null;
let revision = 0;

async function request(path, body, type = "application/json") {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": type },
    body: type === "application/json" ? JSON.stringify(body) : body,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "ورودی را بررسی و دوباره تلاش کنید.");
  }
  return data;
}

function show(panel) {
  for (const name of ["chat", "intake"]) {
    const active = panel === name;
    get(name + "-panel").hidden = !active;
    if (active) get(name + "-tab").setAttribute("aria-current", "page");
    else get(name + "-tab").removeAttribute("aria-current");
  }
}

function submit(formId, handler, errorTarget) {
  const form = get(formId);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    if (button.disabled) return;
    button.disabled = true;
    try {
      await handler();
    } catch (error) {
      errorTarget(error.message);
    } finally {
      button.disabled = false;
    }
  });
}

function addMessage(text, kind, evidence) {
  get("empty").hidden = true;
  const message = document.createElement("article");
  message.className = "message " + kind;
  const paragraph = document.createElement("p");
  if (kind === "user") {
    paragraph.textContent = text;
  } else {
    const links = /\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g;
    let cursor = 0;
    for (const match of text.matchAll(links)) {
      paragraph.append(text.slice(cursor, match.index).replaceAll("**", ""));
      const link = document.createElement("a");
      link.href = match[2];
      link.textContent = match[1].replaceAll("**", "");
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      paragraph.append(link);
      cursor = match.index + match[0].length;
    }
    paragraph.append(text.slice(cursor).replaceAll("**", ""));
  }
  message.append(paragraph);
  if (evidence) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "شواهد پاسخ";
    const pre = document.createElement("pre");
    pre.dir = "ltr";
    pre.textContent = JSON.stringify(evidence, null, 2);
    details.append(summary, pre);
    message.append(details);
  }
  const log = get("messages");
  log.append(message);
  log.scrollTop = log.scrollHeight;
}

get("chat-tab").onclick = () => show("chat");
get("intake-tab").onclick = () => show("intake");
get("source-form").onsubmit = (event) => event.preventDefault();
get("example").onclick = () => {
  get("dataset").value = "";
  get("question").value = "با شواهد منتشرشده FPGA مهارت پرتقاضا، درس مرتبط و پیشنهاد بازنگری را نشان بده";
  get("chat-form").requestSubmit();
};

submit("chat-form", async () => {
  const question = get("question").value.trim();
  if (!question) return;
  const dataset_id = get("dataset").value.trim();
  addMessage(question, "user");
  get("question").value = "";
  const result = await request("/api/chat", { question, dataset_id, session_id: chatSessionId });
  addMessage(result.answer, "assistant", result.evidence);
}, (text) => addMessage(text, "assistant"));

get("kind").onchange = () => {
  const kind = get("kind").value;
  get("file-label").hidden = kind === "api";
  get("file").required = kind !== "api";
  get("file").accept = ({ csv: ".csv", json: ".json,.jsonl", xlsx: ".xlsx", pdf: ".pdf" })[kind] || "";
  get("url-label").hidden = kind !== "api";
  get("url").required = kind === "api";
  get("path-label").hidden = kind !== "api";
};
get("kind").onchange();

function invalidateReview() {
  revision++;
  reviewId = null;
  get("approved").checked = false;
  get("publish-form").hidden = true;
}

function status(text, state = "failed") {
  const target = get("intake-status");
  target.dataset.state = state;
  target.textContent = text;
}

submit("intake-form", async () => {
  invalidateReview();
  draftId = null;
  get("mapping-form").hidden = true;
  get("raw-preview").hidden = true;
  status("در حال دریافت داده…", "received");
  const kind = get("kind").value;
  const records_path = kind === "api" ? get("records-path").value.trim() : "";
  let result;
  if (kind === "api") {
    result = await request("/api/gateway/source", { url: get("url").value.trim(), records_path });
  } else {
    const file = get("file").files[0];
    if (!file) throw new Error("یک فایل انتخاب کنید.");
    const query = new URLSearchParams({ kind, records_path, filename: file.name });
    result = await request("/api/gateway/intake?" + query, file, "application/octet-stream");
  }
  draftId = result.draft_id;
  if (!get("collection-batch").value) get("collection-batch").value = "ui-" + crypto.randomUUID();
  get("detected-contract").textContent = JSON.stringify({
    actual_format: result.actual_format,
    destination: result.destination_alias,
    classification: result.classification,
    mapping: result.mapping,
    missing_fields: result.missing_fields,
    conflicting_fields: result.conflicting_fields,
    candidates: result.diagnostics,
    extraction_errors: result.extraction_errors,
  }, null, 2);
  get("raw-json").textContent = JSON.stringify(result.sample, null, 2);
  get("raw-preview").hidden = false;
  get("mapping-form").hidden = false;
  const unclear = result.inference_status !== "detected";
  status(result.row_count + " رکورد دریافت شد؛ " + (unclear ? "قرارداد یکتا از محتوا مشخص نشد؛ فیلدهای ناسازگار و مفقود را ببینید. انتشار مسدود است." : "مقصد از محتوای رکوردها تشخیص داده شد."), "received");
}, status);

get("mapping-form").addEventListener("input", invalidateReview);
submit("mapping-form", async () => {
  invalidateReview();
  const current = revision;
  const result = await request("/api/gateway/review", {
    draft_id: draftId,
    collection_batch: get("collection-batch").value.trim(),
  });
  if (current !== revision) return;
  if (!result.review_id) {
    get("mapped-json").textContent = JSON.stringify({ destination: result.destination_alias, mapping: result.mapping, missing_fields: result.missing_fields, conflicting_fields: result.conflicting_fields, errors: result.errors, extraction_errors: result.extraction_errors, sample: result.sample, diagnostics: result.diagnostics }, null, 2);
    get("publish-form").hidden = true;
    status("ورودی برای بازبینی نگه داشته شد؛ قرارداد یا نگاشت خطا دارد.", "failed");
    return;
  }
  reviewId = result.review_id;
  get("mapped-json").textContent = JSON.stringify({ format: result.actual_format, dataset_type: result.dataset_type, classification: result.classification, destination_alias: result.destination_alias, backing_index: result.backing_index, row_count: result.row_count, error_count: result.error_count, mapping: result.mapping, sample: result.sample, errors: result.errors }, null, 2);
  get("publish-form").hidden = false;
  status(result.row_count + " ردیف برای بازبینی آماده است. نمونه، نگاشت و مقصد را پیش از تأیید انتشار بررسی کنید.", "ready_for_review");
}, status);

submit("publish-form", async () => {
  if (!reviewId || !get("approved").checked) return;
  status("در حال انتشار…", "ready_for_review");
  const result = await request("/api/gateway/publish", { review_id: reviewId, approved: true });
  invalidateReview();
  get("dataset").value = result.dataset_type;
  get("question").placeholder = "سؤالی دربارهٔ داده‌های منتشرشده بنویسید";
  status(result.verified_record_count + " رکورد منتشر و از مقصد بازخوانی شد: " + result.alias + " → " + result.backing_index, "published");
  show("chat");
  const message = "رسید انتشار: " + result.source_file + "؛ نوع «" + result.dataset_type + "»؛ alias «" + result.alias + "»؛ ایندکس «" + result.backing_index + "»؛ " + result.verified_record_count + " رکورد تأیید شد.";
  addMessage(message, "assistant");
  get("question").focus();
}, status);
