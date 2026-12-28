const chatSessionId = crypto.randomUUID();
"use strict";

const get = (id) => document.getElementById(id);
let draftId = null;
let reviewId = null;
let reviewDigest = null;
let revision = 0;
let identityGeneration = 0;
let intakeVisible = false;
let v1SessionId = "";
let chatGeneration = 0;
let semanticReport = null;
const semanticSelections = Object.create(null);
const v1Mode = get("v1-chat-mode");
const v1Token = get("v1-chat-token");
function resetVisibleConversation() {
  chatGeneration += 1;
  v1SessionId = "";
  get("messages").querySelectorAll(".message").forEach((message) => message.remove());
  get("empty").hidden = false;
}
v1Mode.addEventListener("change", () => {
  get("source-form").hidden = v1Mode.checked;
  updateCredentialVisibility();
  resetVisibleConversation();
});
function updateCredentialVisibility() {
  get("owner-credential").hidden = !intakeVisible && !v1Mode.checked;
}

function invalidateIdentity() {
  identityGeneration++;
  resetVisibleConversation();
  invalidateReview();
  draftId = null;
  semanticReport = null;
  for (const key of Object.keys(semanticSelections)) delete semanticSelections[key];
  get("semantic-map").hidden = true;
  get("semantic-candidates").replaceChildren();
  get("mapping-form").hidden = true;
  get("raw-preview").hidden = true;
  for (const id of ["raw-json", "mapped-json", "detected-contract"]) get(id).textContent = "";
  get("collection-batch").value = "";
  get("file").value = "";
  get("url").value = "";
  get("records-path").value = "";
  status("", "received");
}

v1Token.addEventListener("input", invalidateIdentity);
v1Token.addEventListener("change", invalidateIdentity);

async function discoverV1Chat() {
  const response = await fetch("/api/v1/chat/capabilities", { cache: "no-store" });
  if (!response.ok) return;
  const config = await response.json();
  if (config.available && config.authentication === "bearer") get("v1-chat-options").hidden = false;
}
discoverV1Chat().catch(() => {});


async function request(path, body, type = "application/json", authenticated = false) {
  const headers = { "Content-Type": type };
  if (authenticated) {
    const credential = v1Token.value.trim();
    if (!credential) throw new Error("توکن مالک نشست را وارد کنید.");
    headers.Authorization = "Bearer " + credential;
  }
  const response = await fetch(path, {
    method: "POST",
    headers,
    body: type === "application/json" ? JSON.stringify(body) : body,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "ورودی را بررسی و دوباره تلاش کنید.");
  }
  return data;
}

function show(panel) {
  intakeVisible = panel === "intake";
  updateCredentialVisibility();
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
    const identity = identityGeneration;
    button.disabled = true;
    try {
      await handler();
    } catch (error) {
      if (identity === identityGeneration) errorTarget(error.message);
    } finally {
      button.disabled = false;
    }
  });
}

function addMessage(text, kind, evidence, chart) {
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
  if (chart?.url && chart.url.startsWith("http://127.0.0.1:5601/app/dashboards#/view/")) {
    const frame = document.createElement("iframe");
    frame.title = chart.title;
    frame.src = chart.url;
    frame.width = "100%";
    frame.height = "460";
    frame.loading = "lazy";
    message.append(frame);
  }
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
  const generation = chatGeneration;
  const useV1 = v1Mode.checked;
  const credential = useV1 ? v1Token.value.trim() : "";
  if (useV1 && !credential) throw new Error("توکن مالک نشست را وارد کنید.");
  addMessage(question, "user");
  get("question").value = "";
  if (!useV1) {
    const result = await request("/api/chat", { question, dataset_id, session_id: chatSessionId });
    if (generation === chatGeneration) addMessage(result.answer, "assistant", result.evidence);
    return;
  }
  const sendV1 = (sessionId) => fetch("/api/v1/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + credential },
    body: JSON.stringify({ question, session_id: sessionId }),
    cache: "no-store",
  });
  let response = await sendV1(v1SessionId);
  let result = await response.json();
  if (generation !== chatGeneration) return;
  // The backend rejects an unknown session before executing any read. A
  // service restart can invalidate it; start one fresh session in that case.
  if (response.status === 404 && v1SessionId && result.detail === "Conversation unavailable.") {
    v1SessionId = "";
    addMessage("نشست قبلی در دسترس نیست؛ پرسش در نشست تازه ارسال می‌شود.", "assistant");
    response = await sendV1("");
    result = await response.json();
    if (generation !== chatGeneration) return;
  }
  if (response.status === 429 && typeof result.answer === "string") {
    v1SessionId = result.session_id || v1SessionId;
    addMessage(result.answer, "assistant");
    return;
  }
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "گفت‌وگوی V1 در دسترس نیست.");
  v1SessionId = result.session_id;
  addMessage(result.answer, "assistant", result.evidence, result.chart);

}, (text) => addMessage(text, "assistant"));

get("kind").onchange = () => {
  const kind = get("kind").value;
  get("file-label").hidden = kind === "api";
  get("file").required = kind !== "api";
  get("file").accept = ({ csv: ".csv", json: ".json,.jsonl", xlsx: ".xlsx", pdf: ".pdf" })[kind] || "";
  get("url-label").hidden = kind !== "api";
  get("url").required = kind === "api";
  get("path-label").hidden = kind !== "api";
  get("api-contract-settings").hidden = kind !== "api";
  get("api-host-settings").hidden = kind !== "api";
};
get("kind").onchange();

async function loadApiHosts() {
  const response = await fetch("/api/gateway/api-hosts");
  const result = await response.json();
  const list = get("api-host-list");
  list.replaceChildren();
  for (const host of result.hosts || []) {
    const item = document.createElement("li");
    item.append(document.createTextNode(host + " "));
    if (result.management_enabled) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "حذف";
      remove.onclick = async () => {
        try {
          const deleted = await fetch("/api/gateway/api-hosts/" + encodeURIComponent(host), {
            method: "DELETE",
            headers: { "X-NexusOps-Admin-Token": get("api-host-token").value },
          });
          const body = await deleted.json();
          if (!deleted.ok) throw new Error(body.detail || "حذف دامنه انجام نشد.");
          get("api-host-status").textContent = "دامنه حذف شد.";
          await loadApiHosts();
        } catch (error) {
          get("api-host-status").textContent = error.message;
        }
      };
      item.append(remove);
    }
    list.append(item);
  }
  if (!result.management_enabled) {
    get("api-host-status").textContent = "ثبت دامنه از رابط غیرفعال است؛ مدیر سیستم باید رمز مدیریتی را یک‌بار در تنظیم استقرار تعریف کند.";
    get("api-host-add").disabled = true;
  } else {
    get("api-host-add").disabled = false;
  }
}

get("api-host-add").onclick = async () => {
  try {
    const response = await fetch("/api/gateway/api-hosts", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-NexusOps-Admin-Token": get("api-host-token").value,
      },
      body: JSON.stringify({ host: get("api-host").value.trim() }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "ثبت دامنه انجام نشد.");
    get("api-host").value = "";
    get("api-host-status").textContent = "دامنه ثبت شد و برای دریافت‌های بعدی می‌ماند.";
    await loadApiHosts();
  } catch (error) {
    get("api-host-status").textContent = error.message;
  }
};

loadApiHosts().catch((error) => { get("api-host-status").textContent = error.message; });

function invalidateReview() {
  revision++;
  reviewId = null;
  reviewDigest = null;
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
  get("semantic-map").hidden = true;
  get("semantic-candidates").replaceChildren();
  semanticReport = null;
  for (const key of Object.keys(semanticSelections)) delete semanticSelections[key];
  get("raw-preview").hidden = true;
  const identity = identityGeneration;
  status("در حال دریافت داده…", "received");
  const kind = get("kind").value;
  const records_path = kind === "api" ? get("records-path").value.trim() : "";
  let result;
  if (kind === "api") {
    const source = { url: get("url").value.trim(), records_path };
    const versioned = {
      dataset_id: get("api-dataset-id").value.trim(),
      contract_version: get("api-contract-version").value.trim(),
      contract_digest: get("api-contract-digest").value.trim(),
    };
    const mappingText = get("api-field-mapping").value.trim();
    if (Object.values(versioned).some(Boolean) || mappingText) {
      if (!Object.values(versioned).every(Boolean) || !mappingText) {
        throw new Error("برای دریافت نسخه‌دار، شناسه، نسخه، هش قرارداد و نگاشت را کامل وارد کنید.");
      }
      let field_mapping;
      try { field_mapping = JSON.parse(mappingText); }
      catch { throw new Error("نگاشت فیلدها باید یک شیء JSON معتبر باشد."); }
      if (!field_mapping || Array.isArray(field_mapping) || typeof field_mapping !== "object" ||
          Object.keys(field_mapping).length === 0 ||
          Object.values(field_mapping).some((field) => typeof field !== "string" || !field.trim())) {
        throw new Error("نگاشت باید یک شیء JSON غیرخالی با نام فیلد مقصد متنی باشد.");
      }
      Object.assign(source, versioned, { field_mapping });
    }
    result = await request("/api/gateway/source", source, "application/json", true);
  } else {
    const file = get("file").files[0];
    if (!file) throw new Error("یک فایل انتخاب کنید.");
    const query = new URLSearchParams({ kind, records_path, filename: file.name });
    result = await request("/api/gateway/intake?" + query, file, "application/octet-stream", true);
  }
  if (identity !== identityGeneration) return;
  draftId = result.draft_id;
  if (result.contract_version) {
    get("di7-dataset-id").value = result.dataset_type || "";
    get("di7-contract-version").value = result.contract_version;
    get("di7-contract-digest").value = result.contract_digest || "";
  }
  get("semantic-map").hidden = result.semantic_mapping_available !== true;
  if (!get("collection-batch").value) get("collection-batch").value = "ui-" + crypto.randomUUID();
  get("detected-contract").textContent = JSON.stringify({
    actual_format: result.actual_format,
    destination: result.destination_alias,
    classification: result.classification,
    mapping: result.mapping,
    missing_fields: result.missing_fields,
    conflicting_fields: result.conflicting_fields,
    candidates: result.diagnostics,
    schema_discovery: result.schema_discovery,
    extraction_errors: result.extraction_errors,
  }, null, 2);
  get("raw-json").textContent = JSON.stringify(result.sample, null, 2);
  get("raw-preview").hidden = false;
  get("mapping-form").hidden = false;
  const unclear = !["detected", "contract_selected"].includes(result.inference_status);
  status(result.row_count + " رکورد دریافت شد؛ " + (unclear ? "قرارداد یکتا از محتوا مشخص نشد؛ فیلدهای ناسازگار و مفقود را ببینید. انتشار مسدود است." : "مقصد از محتوای رکوردها تشخیص داده شد."), "received");
}, status);

function renderSemanticCandidates(report) {
  const container = get("semantic-candidates");
  container.replaceChildren();
  for (const field of report.fields || []) {
    const candidates = (field.candidates || []).filter((candidate) =>
      candidate.dataset_id === report.dataset_id &&
      candidate.direct_projection_eligible === true &&
      candidate.requires_human_review === true &&
      candidate.automatically_accepted === false
    );
    if (!candidates.length) continue;
    const label = document.createElement("label");
    const title = document.createElement("span");
    title.textContent = field.source_field + " (" + field.source_type + ")";
    const select = document.createElement("select");
    select.setAttribute("aria-label", "نگاشت مقصد برای " + field.source_field);
    const explanation = document.createElement("small");
    explanation.textContent = candidates.map((candidate) =>
      candidate.target_field + ": " + (candidate.rationale || "بدون توضیح") +
      (typeof candidate.confidence === "number" ? " (" + Math.round(candidate.confidence * 100) + "%)" : "")
    ).join(" | ");
    const empty = document.createElement("option");
    empty.value = "";
    empty.textContent = "انتخاب دستی مقصد";
    select.append(empty);
    for (const candidate of candidates) {
      const option = document.createElement("option");
      option.value = candidate.target_field;
      option.textContent = candidate.target_field + " — " + candidate.relation +
        " — " + candidate.origin;
      select.append(option);
    }
    select.addEventListener("change", () => {
      if (select.value) semanticSelections[field.source_field] = select.value;
      else delete semanticSelections[field.source_field];
      invalidateReview();
    });
    label.append(title, select, explanation);
    container.append(label);
  }
}

get("semantic-map").onclick = async () => {
  if (!draftId) return;
  const generation = identityGeneration;
  const button = get("semantic-map");
  button.disabled = true;
  try {
    const report = await request("/api/gateway/semantic-mapping", { draft_id: draftId }, "application/json", true);
    if (generation !== identityGeneration) return;
    semanticReport = report;
    for (const key of Object.keys(semanticSelections)) delete semanticSelections[key];
    renderSemanticCandidates(report);
    status("پیشنهادها آماده‌اند؛ فقط نگاشت‌هایی را که خودتان بررسی و انتخاب می‌کنید وارد بازبینی کنید.", "received");
  } catch (error) {
    if (generation === identityGeneration) status(error.message, "failed");
  } finally {
    button.disabled = false;
  }
};

get("mapping-form").addEventListener("input", invalidateReview);
submit("mapping-form", async () => {
  invalidateReview();
  const current = revision;
  const body = {
    draft_id: draftId,
    collection_batch: get("collection-batch").value.trim(),
  };
  const field_mapping = Object.fromEntries(Object.entries(semanticSelections)
    .filter(([source, target]) => source && target));
  const versioned = {
    dataset_id: get("di7-dataset-id").value.trim(),
    contract_version: get("di7-contract-version").value.trim(),
    contract_digest: get("di7-contract-digest").value.trim(),
  };
  if (Object.values(versioned).some(Boolean)) Object.assign(body, versioned);
  else if (Object.keys(field_mapping).length) body.field_mapping = field_mapping;
  const result = await request("/api/gateway/review", body, "application/json", true);
  if (current !== revision) return;
  if (!result.review_id || !result.artifact_digest) {
    get("mapped-json").textContent = JSON.stringify({ destination: result.destination_alias, mapping: result.mapping, missing_fields: result.missing_fields, conflicting_fields: result.conflicting_fields, errors: result.errors, extraction_errors: result.extraction_errors, sample: result.sample, diagnostics: result.diagnostics }, null, 2);
    get("publish-form").hidden = true;
    status("ورودی برای بازبینی نگه داشته شد؛ قرارداد یا نگاشت خطا دارد.", "failed");
    return;
  }
  reviewId = result.review_id;
  reviewDigest = result.artifact_digest;
  get("approved").checked = false;
  get("mapped-json").textContent = JSON.stringify({ format: result.actual_format, dataset_type: result.dataset_type, classification: result.classification, destination_alias: result.destination_alias, backing_index: result.backing_index, artifact_digest: result.artifact_digest, row_count: result.row_count, error_count: result.error_count, mapping: result.mapping, sample: result.sample, errors: result.errors }, null, 2);
  get("publish-form").hidden = false;
  status(result.row_count + " ردیف برای بازبینی آماده است. نمونه، نگاشت و مقصد را پیش از تأیید انتشار بررسی کنید.", "ready_for_review");
}, status);

submit("publish-form", async () => {
  if (!reviewId || !reviewDigest || !get("approved").checked) return;
  status("در حال انتشار…", "ready_for_review");
  const identity = identityGeneration;
  const result = await request("/api/gateway/publish", { review_id: reviewId, artifact_digest: reviewDigest, approved: true }, "application/json", true);
  if (identity !== identityGeneration) return;
  invalidateReview();
  get("dataset").value = result.dataset_type;
  get("question").placeholder = "سؤالی دربارهٔ داده‌های منتشرشده بنویسید";
  status(result.verified_record_count + " رکورد منتشر و از مقصد بازخوانی شد: " + result.alias + " → " + result.backing_index, "published");
  show("chat");
  const message = "رسید انتشار: " + result.source_file + "؛ نوع «" + result.dataset_type + "»؛ alias «" + result.alias + "»؛ ایندکس «" + result.backing_index + "»؛ " + result.verified_record_count + " رکورد تأیید شد.";
  addMessage(message, "assistant");
  get("question").focus();
}, status);
