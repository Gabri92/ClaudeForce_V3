"use strict";
// Dashboard of the Manual: calls the API and draws the answers. Every server or user string
// goes into the page with textContent only (no HTML injection from sites or PDFs).

const API = "/api";
const SECTION_LABELS = {
  profile: "Profilo",
  offer: "Offerta",
  ideal_client: "Cliente ideale",
  zones: "Zone",
  known_sources: "Fonti note",
  criteria: "Criteri e pesi",
  need_signals: "Segnali di bisogno",
  rules: "Regole (fisse)",
  decisions: "Decisioni",
};
const FIXED_SECTION = "rules";

const $ = (id) => document.getElementById(id);

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, onClick) {
  const node = el("button", label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function showError(message) {
  $("error").textContent = message || "";
  $("error").hidden = !message;
}

function errorText(data) {
  return data && typeof data.detail === "string" ? data.detail : "Errore inatteso del server.";
}

async function api(method, path, body) {
  const options = { method, headers: { "X-ClaudeForce": "1" } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(API + path, options);
  let data = null;
  try {
    data = await response.json();
  } catch (_) {
    data = null;
  }
  if (!response.ok) throw new Error(errorText(data));
  return data;
}

// Runs an action, shows its error if any, then redraws the whole page.
async function act(action) {
  showError("");
  try {
    await action();
  } catch (error) {
    showError(error.message);
  }
  await refresh();
}

async function refresh() {
  try {
    const state = await api("GET", "/manual");
    render(state);
    await loadVersions(state.manual !== null);
    await loadProposals(state.manual !== null);
  } catch (error) {
    showError(error.message);
  }
}

function render(state) {
  const exists = state.manual !== null;
  $("empty").hidden = exists;
  $("profile-box").hidden = !exists;
  $("status-box").hidden = !exists;
  $("sections-box").hidden = !exists;
  $("versions-box").hidden = !exists;
  $("proposals-box").hidden = !exists;
  if (!exists) return;
  renderStatus(state);
  renderSections(state.manual);
}

function renderStatus(state) {
  const list = $("missing");
  list.replaceChildren();
  for (const path of state.missing) list.append(el("li", "✗ " + path));
  $("status-ok").hidden = state.missing.length > 0;
  const question = state.next_question;
  $("question-box").hidden = question === null;
  if (question) {
    $("question-text").textContent = question.question;
    $("question-text").dataset.path = question.path;
  }
}

function renderSections(manual) {
  const box = $("sections");
  box.replaceChildren();
  for (const [name, section] of Object.entries(manual.sections)) {
    const wrap = el("div", undefined, "section-block");
    wrap.append(el("h3", SECTION_LABELS[name] || name));
    wrap.append(el("p", section.text || "(testo vuoto)"));
    if (name !== FIXED_SECTION) wrap.append(textEditor(name, section.text));
    for (const [field, value] of Object.entries(section.fields)) {
      wrap.append(fieldRow(name, field, value, section.unverified.includes(field)));
    }
    box.append(wrap);
  }
}

function textEditor(section, current) {
  const holder = el("div");
  holder.append(button("Modifica testo", () => {
    const area = el("textarea");
    area.rows = 4;
    area.value = current || "";
    const save = button("Salva testo", () =>
      act(() => api("PUT", `/manual/sections/${section}/text`, { text: area.value })));
    holder.replaceChildren(area, save);
  }));
  return holder;
}

function fieldRow(section, field, value, unverified) {
  const row = el("div", undefined, "field");
  const shown = typeof value === "string" ? value : JSON.stringify(value);
  row.append(el("strong", field + ": "), el("span", shown));
  if (unverified) row.append(el("span", " (non verificato)", "unverified"));
  if (section === FIXED_SECTION) return row;
  row.append(" ", button("Modifica", () => {
    const area = el("textarea");
    area.rows = 3;
    area.value = shown;
    const save = button("Salva", () => act(() => saveField(section, field, value, area.value)));
    row.replaceChildren(el("strong", field + ": "), area, save);
  }));
  return row;
}

// A text field is sent as typed; any other field must be JSON (a list, or an object of weights).
async function saveField(section, field, original, typed) {
  let value = typed;
  if (typeof original !== "string") {
    try {
      value = JSON.parse(typed);
    } catch (_) {
      throw new Error("Il valore deve essere in formato JSON, ad esempio [\"Python\"].");
    }
  }
  await api("PUT", "/manual/fields", { path: `${section}.${field}`, value });
}

async function loadVersions(exists) {
  const list = $("versions");
  list.replaceChildren();
  $("version-view").hidden = true;
  if (!exists) return;
  const versions = await api("GET", "/manual/versions");
  for (const version of versions) {
    const label = `Versione ${version.version} - ${version.created_by} - ${version.created_at}`;
    const item = el("li", label);
    item.append(" ", button("Vedi", () => showVersion(version.version)));
    list.append(item);
  }
}

async function showVersion(number) {
  showError("");
  try {
    const manual = await api("GET", `/manual/versions/${number}`);
    const view = $("version-view");
    view.textContent = JSON.stringify(manual, null, 2);
    view.hidden = false;
  } catch (error) {
    showError(error.message);
  }
}

async function loadProposals(exists) {
  const box = $("proposals");
  box.replaceChildren();
  if (!exists) return;
  const proposals = await api("GET", "/manual/proposals");
  $("proposals-box").hidden = proposals.length === 0;
  for (const proposal of proposals) {
    const item = el("div", undefined, "field");
    item.append(el("strong", proposal.type), el("pre", JSON.stringify(proposal.payload, null, 2)));
    item.append(button("Conferma", () =>
      act(() => api("POST", `/proposals/${proposal.id}/confirm`))));
    item.append(" ", button("Rimanda", () =>
      act(() => api("POST", `/proposals/${proposal.id}/reject`))));
    box.append(item);
  }
}

async function readPdfAsBase64(file) {
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("Il file non si legge."));
    reader.readAsDataURL(file);
  });
  return url.slice(url.indexOf(",") + 1);
}

async function createWithAi() {
  const file = $("profile-file").files[0];
  const url = $("profile-url").value.trim();
  const text = $("profile-text").value.trim();
  let body;
  if (file) body = { kind: "pdf", data: await readPdfAsBase64(file) };
  else if (url) body = { kind: "url", data: url };
  else if (text) body = { kind: "text", data: text };
  else throw new Error("Carica un PDF, indica un indirizzo web o incolla un testo.");
  await api("POST", "/manual/profile", body);
}

async function answerQuestion() {
  const path = $("question-text").dataset.path;
  await api("POST", "/manual/answer", { path, text: $("answer-text").value });
  $("answer-text").value = "";
}

$("create").addEventListener("click", () => act(() => api("POST", "/manual")));

$("profile-go").addEventListener("click", async (event) => {
  const go = event.currentTarget;
  go.disabled = true;
  go.textContent = "Attendere...";
  await act(createWithAi);
  go.disabled = false;
  go.textContent = "Crea il Manuale con AI";
});

$("answer-go").addEventListener("click", () => act(answerQuestion));

refresh();
