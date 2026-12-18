"use strict";
// Dashboard of the Manual: calls the API and draws the answers. Every server or user string
// goes into the page with textContent only (no HTML injection from sites or PDFs), and a link
// is built only for an http(s) address.

const API = "/api";
const SECTIONS = [
  ["profile", "Profile"],
  ["offer", "Offer"],
  ["ideal_client", "Ideal client"],
  ["zones", "Zones"],
  ["known_sources", "Known sources"],
  ["criteria", "Criteria and weights"],
  ["need_signals", "Need signals"],
  ["rules", "Rules"],
  ["decisions", "Decisions"],
];
const FIXED_SECTION = "rules";
// The fields of the template, in order. The API does not list them: an unknown field that is
// in the Manual is shown after these.
const FIELDS = {
  profile: [["skills", "Skills", "list"], ["summary", "Summary", "str"]],
  offer: [["services", "Services", "list"], ["rates", "Rates", "str"]],
  ideal_client: [
    ["sectors", "Sectors", "list"],
    ["size", "Size", "str"],
    ["avoid", "To avoid", "list"],
    ["roles", "Roles to contact", "list"],
  ],
  zones: [["countries", "Countries", "list"], ["home", "Home", "str"], ["languages", "Languages", "list"]],
  known_sources: [["items", "Sources", "dicts"]],
  criteria: [["weights", "Weights", "weights"]],
  need_signals: [["items", "Signals", "list"]],
  rules: [],
  decisions: [["items", "Decisions", "dicts"]],
};
const PROPOSAL_TITLES = {
  manual_change: "Proposed change",
  known_source: "New known source",
  decision: "New decision",
  weights: "New criteria weights",
};
const AUTHORS = { user: "user", agent: "agent", app: "app" };
const LEADS = {
  upload: "The Manual does not exist yet.",
  reading: "The agent is filling in the Manual from your profile.",
  chat: "Answer the questions: then the Manual is ready.",
  manual:
    "The permanent context of all agents: the agent fills it in from your profile, you correct it whenever you like.",
};
const PROFILE_KEY = "cf_profile";
const CHAT_KEY = "cf_chat";
const READING_STEPS = [
  ["now", "Reading the profile and filling in the sections of the Manual"],
  ["todo", "Checking the required fields"],
];

const $ = (id) => document.getElementById(id);
let busy = false; // the profile is being read by the agent
let uploading = false; // the upload form is open although the Manual exists
let skipChat = false; // the user opens the Manual with fields still missing
let pickedFile = null;
let lastState = null;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, onClick, className) {
  const node = el("button", label, className);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function safeLink(url, text) {
  if (!/^https?:\/\//i.test(url)) return el("span", text || url);
  const link = el("a", text || url);
  link.setAttribute("href", url);
  link.setAttribute("target", "_blank");
  link.setAttribute("rel", "noopener noreferrer");
  return link;
}

function showError(message) {
  $("error").textContent = message || "";
  $("error").hidden = !message;
}

function errorText(data) {
  return data && typeof data.detail === "string" ? data.detail : "Unexpected server error.";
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

// ---- Small stores in the browser: the name of the uploaded profile, the chat so far --------
function readStore(key) {
  try {
    return JSON.parse(localStorage.getItem(key)) || null;
  } catch (_) {
    return null;
  }
}

function writeStore(key, value) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch (_) {
    // A browser that refuses storage just loses the history of the chat.
  }
}

function chatStore() {
  const stored = readStore(CHAT_KEY);
  const ok = stored && Array.isArray(stored.turns) && Number.isInteger(stored.total);
  return ok ? stored : { total: 0, turns: [] };
}

// ---- Sections: state of each one --------------------------------------------------------------
function fieldLabel(path) {
  const [section, field] = path.split(".");
  const found = (FIELDS[section] || []).find((item) => item[0] === field);
  return found ? found[1] : field;
}

function isEmpty(value) {
  if (value === null || value === undefined || value === "") return true;
  if (Array.isArray(value)) return value.length === 0;
  if (typeof value === "object") return Object.keys(value).length === 0;
  return false;
}

// "ok" compilata, "warn" mancano campi obbligatori, "todo" da compilare, "fixed" fissa.
function sectionState(name, section, missing) {
  if (name === FIXED_SECTION) return { kind: "fixed", mark: "✓", text: "fixed" };
  const lacking = missing.filter((path) => path.startsWith(name + "."));
  if (lacking.length > 0) {
    const names = lacking.map((path) => fieldLabel(path).toLowerCase()).join(", ");
    return { kind: "warn", mark: "!", text: `missing: ${names}` };
  }
  const filled =
    section && ((section.text || "").trim() !== "" || Object.values(section.fields).some((v) => !isEmpty(v)));
  return filled
    ? { kind: "ok", mark: "✓", text: "filled in" }
    : { kind: "todo", mark: "○", text: "to fill in" };
}

function markNode(state) {
  const cls = state.kind === "ok" ? "mark ok" : state.kind === "warn" ? "mark warn" : "mark";
  return el("span", state.mark, cls);
}

function renderStatusList(manual, missing, reading) {
  const list = $("status-list");
  list.replaceChildren();
  for (const [name, title] of SECTIONS) {
    const item = el("li");
    if (reading) {
      item.append(el("span", "…", "mark"), el("span", title, "name"), el("span", "being filled in", "note"));
    } else {
      const state = manual
        ? sectionState(name, manual.sections[name], missing)
        : { kind: "todo", mark: "○", text: "" };
      item.append(markNode(state), el("span", title, "name"));
      if (manual) item.append(el("span", state.text, "note"));
    }
    list.append(item);
  }
}

// ---- Views ------------------------------------------------------------------------------------
function chooseView(state) {
  if (busy) return "reading";
  if (state.manual === null || uploading) return "upload";
  if (state.next_question !== null && !skipChat) return "chat";
  return "manual";
}

function showView(view) {
  $("lead").textContent = LEADS[view];
  $("intro-view").hidden = view === "manual";
  $("manual-view").hidden = view !== "manual";
  $("upload-box").hidden = view !== "upload";
  $("reading-box").hidden = view !== "reading";
  $("chat-box").hidden = view !== "chat";
  const upload = view === "upload";
  $("side-title").textContent = upload ? "What happens next" : "Sections of the Manual";
  $("next-steps").hidden = !upload;
  $("status-title").hidden = !upload;
  $("side-hint").hidden = upload;
  $("empty-alt").hidden = !(upload && lastState && lastState.manual === null);
  $("upload-cancel").hidden = !(upload && lastState && lastState.manual !== null);
  $("upload-again-chat").hidden = view !== "chat";
}

async function refresh() {
  try {
    const state = await api("GET", "/manual");
    lastState = state;
    const view = chooseView(state);
    showView(view);
    if (view === "upload" || view === "reading") {
      renderStatusList(state.manual, state.missing, view === "reading");
      if (view === "reading") renderReading();
    } else if (view === "chat") {
      renderStatusList(state.manual, state.missing, false);
      renderChat(state);
    } else {
      renderManual(state);
      await loadVersions();
      await loadProposals();
    }
  } catch (error) {
    showError(error.message);
  }
}

// ---- Reading: what the agent is doing ----------------------------------------------------------
function renderReading() {
  const list = $("reading-steps");
  list.replaceChildren();
  const profile = readStore(PROFILE_KEY);
  const name = profile && profile.name ? profile.name : "the profile";
  const first = el("li");
  first.append(el("span", "✓", "mark ok"), el("span", `Received ${name}`));
  list.append(first);
  for (const [kind, text] of READING_STEPS) {
    const item = el("li", undefined, kind === "now" ? "now" : "");
    item.append(el("span", kind === "now" ? "●" : "○", kind === "now" ? "mark ok" : "mark"), el("span", text));
    list.append(item);
  }
}

// ---- Chat: one question at a time ---------------------------------------------------------------
function bubble(text, me) {
  return el("div", text, me ? "bubble me" : "bubble");
}

function renderChat(state) {
  const store = chatStore();
  const left = state.missing.length;
  if (store.total === 0 || store.total < left) {
    store.total = left;
    store.turns = [];
    writeStore(CHAT_KEY, store);
  }
  const number = Math.min(store.total, store.total - left + 1);
  $("chat-count").textContent = `Question ${number} of ${store.total}`;
  $("chat-bar").setAttribute("style", `width: ${Math.round(((number - 1) / store.total) * 100)}%`);
  const box = $("chat");
  box.replaceChildren();
  box.append(
    bubble(
      store.turns.length === 0
        ? "I read your profile. To start a search I still need some data."
        : "To start a search I still need some data.",
    ),
  );
  for (const turn of store.turns) box.append(bubble(turn.text, turn.me));
  const question = state.next_question;
  box.append(bubble(question.question));
  $("answer-text").dataset.path = question.path;
  $("answer-text").value = "";
  $("answer-go").disabled = false;
  $("answer-go").textContent = "Rispondi";
  box.scrollTop = box.scrollHeight;
  $("answer-text").focus();
}

async function answerQuestion() {
  const path = $("answer-text").dataset.path;
  const text = $("answer-text").value;
  if (!text.trim()) throw new Error("Write an answer.");
  const asked = lastState && lastState.next_question ? lastState.next_question.question : "";
  $("answer-go").disabled = true;
  $("answer-go").textContent = "Please wait...";
  await api("POST", "/manual/answer", { path, text });
  const store = chatStore();
  store.turns.push({ me: false, text: asked }, { me: true, text });
  writeStore(CHAT_KEY, store);
}

// ---- The compiled Manual -----------------------------------------------------------------------
function renderManual(state) {
  const manual = state.manual;
  const index = $("index");
  index.replaceChildren(el("h3", "SEZIONI"));
  const holder = $("sections");
  holder.replaceChildren();
  for (const [position, [name, title]] of SECTIONS.entries()) {
    const section = manual.sections[name] || { text: "", fields: {}, unverified: [] };
    const status = sectionState(name, section, state.missing);
    const link = el("a");
    link.setAttribute("href", `#sec-${name}`);
    link.append(markNode(status), title);
    index.append(link);
    holder.append(sectionCard(name, `${position + 1}. ${title}`, section, status));
  }
  renderBanner(state, manual);
  renderProfileInfo();
}

function renderBanner(state, manual) {
  const banner = $("banner");
  banner.replaceChildren();
  banner.className = state.missing.length === 0 ? "banner" : "banner todo";
  const date = String(manual.created_at).slice(0, 10);
  if (state.missing.length === 0) {
    banner.append(
      el("strong", "✓ Manual complete"),
      el("span", `All required fields are filled in. Version ${manual.version}, edited on ${date}.`),
    );
    const go = el("a", "Choose the zones", "button primary grow");
    go.setAttribute("href", "zones.html");
    banner.append(go);
  } else {
    const names = state.missing.map(fieldLabel).join(", ");
    banner.append(
      el("strong", "Data is missing"),
      el("span", `To start a search you need: ${names}. Version ${manual.version}.`),
    );
    if (state.next_question) {
      banner.append(button("Answer the questions", () => {
        skipChat = false;
        refresh();
      }, "primary grow"));
    }
  }
}

function sectionCard(name, title, section, status) {
  const card = el("section", undefined, "msec");
  card.id = `sec-${name}`;
  const head = el("div", undefined, "msec-head");
  head.append(el("span", status.mark, "num"), el("h2", title));
  const badge = { ok: "Filled in", warn: "Data missing", todo: "To fill in", fixed: "Fixed" }[status.kind];
  head.append(el("span", badge, "pill flat"));
  card.append(head);
  const textBox = el("div");
  const fixed = name === FIXED_SECTION;
  const fillText = () => {
    textBox.replaceChildren();
    if ((section.text || "").trim()) textBox.append(el("p", section.text, "msec-text"));
  };
  fillText();
  if (!fixed) {
    head.append(button("Edit text", () => editText(name, section, textBox, fillText), "small"));
  }
  card.append(textBox);
  const rows = el("div");
  const known = FIELDS[name] || [];
  const names = new Set(known.map((item) => item[0]));
  const extra = Object.keys(section.fields).filter((key) => !names.has(key));
  const all = [...known, ...extra.map((key) => [key, key, "other"])];
  for (const [field, label, type] of all) {
    rows.append(fieldRow(name, field, label, type, section.fields[field], section.unverified.includes(field)));
  }
  card.append(rows);
  return card;
}

function editText(name, section, box, restore) {
  const area = el("textarea");
  area.rows = 4;
  area.value = section.text || "";
  const actions = el("div", undefined, "actions");
  actions.append(
    button("Save text", () => act(() => api("PUT", `/manual/sections/${name}/text`, { text: area.value })), "primary small"),
    button("Annulla", restore, "small"),
  );
  box.replaceChildren(area, actions);
  area.focus();
}

// ---- A field: readable value, pills, bars, and its own editor ---------------------------------
function chipList(items) {
  const chips = el("div", undefined, "chips");
  for (const item of items) chips.append(el("span", String(item), "pill"));
  return chips;
}

function weightBars(weights) {
  const bars = el("div", undefined, "bars");
  for (const [name, raw] of Object.entries(weights)) {
    const value = Number(raw);
    const width = Number.isFinite(value) ? Math.max(0, Math.min(100, value * 3)) : 0;
    const fill = el("span");
    fill.setAttribute("style", `width: ${width}%`);
    const bar = el("span", undefined, "bar");
    bar.append(fill);
    const row = el("div", undefined, "bar-row");
    row.append(el("span", name, "bar-name"), bar, el("span", String(raw), "bar-value"));
    bars.append(row);
  }
  return bars;
}

function hostAndPath(url) {
  try {
    const parsed = new URL(url);
    return parsed.host + (parsed.pathname === "/" ? "" : parsed.pathname);
  } catch (_) {
    return url;
  }
}

function dictItem(item) {
  const box = el("div", undefined, "stack");
  if (item === null || typeof item !== "object") {
    box.append(el("span", String(item)));
    return box;
  }
  if (typeof item.url === "string") {
    box.append(safeLink(item.url, hostAndPath(item.url)));
    const parts = [];
    if (item.zone) parts.push(`zone: ${item.zone}`);
    if (item.checked_on) parts.push(`checked on ${item.checked_on}`);
    if (typeof item.reading_allowed === "boolean") {
      parts.push(item.reading_allowed ? "reading allowed" : "reading not allowed");
    }
    box.append(el("span", parts.join(" · "), "hint"));
  } else if (typeof item.text === "string") {
    box.append(el("span", `${item.on ? item.on + " — " : ""}${item.text}`));
    if (item.source_ref) box.append(el("span", `source: ${item.source_ref}`, "hint"));
  } else {
    box.append(el("span", Object.entries(item).map(([k, v]) => `${k}: ${v}`).join(", ")));
  }
  return box;
}

function valueNode(type, value, field) {
  if (type === "weights" && value && typeof value === "object") return weightBars(value);
  if (type === "dicts" && Array.isArray(value)) {
    const box = el("div", undefined, "stack");
    for (const item of value) box.append(dictItem(item));
    return box;
  }
  if (Array.isArray(value)) {
    const plain = value.every((item) => typeof item === "string" || typeof item === "number");
    if (plain) return field === "items" ? bulletList(value) : chipList(value);
    const box = el("div", undefined, "stack");
    for (const item of value) box.append(dictItem(item));
    return box;
  }
  if (typeof value === "string") return field === "size" ? chipList([value]) : el("span", value);
  return el("span", JSON.stringify(value));
}

function bulletList(items) {
  const list = el("ul");
  for (const item of items) list.append(el("li", String(item)));
  return list;
}

function fieldRow(section, field, label, type, value, unverified) {
  const row = el("div", undefined, "frow");
  row.append(el("span", label, "flabel"));
  const shown = el("div", undefined, "fvalue");
  if (isEmpty(value)) {
    const none = section === "decisions" ? "No decision yet." : "Not specified";
    shown.append(el("span", none, "muted"));
  } else {
    shown.append(valueNode(type, value, field));
  }
  if (unverified) shown.append(el("span", "unverified", "unverified"));
  row.append(shown);
  if (section === FIXED_SECTION) return row;
  const side = el("div");
  side.append(button("Edit", () => editField(row, shown, side, section, field, type, value), "small"));
  row.append(side);
  return row;
}

// Text for the editor: a list one item per line, weights as "criterio: numero", the rest as typed.
function editorText(type, value) {
  if (isEmpty(value)) return "";
  if (type === "list" && Array.isArray(value)) return value.join("\n");
  if (type === "weights" && typeof value === "object") {
    return Object.entries(value).map(([k, v]) => `${k}: ${v}`).join("\n");
  }
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function parseEditor(type, typed) {
  if (type === "str") return typed;
  if (type === "list") return typed.split("\n").map((line) => line.trim()).filter(Boolean);
  if (type === "weights") {
    const weights = {};
    for (const line of typed.split("\n").map((l) => l.trim()).filter(Boolean)) {
      const match = /^(.+?)\s*[:=]\s*(\d+)$/.exec(line);
      if (!match) throw new Error("Write one criterion per line, for example: sector: 20");
      weights[match[1]] = Number(match[2]);
    }
    return weights;
  }
  try {
    return JSON.parse(typed);
  } catch (_) {
    throw new Error('Il valore deve essere in formato JSON, ad esempio ["Python"].');
  }
}

function editField(row, shown, side, section, field, type, value) {
  const area = el("textarea");
  area.rows = type === "str" ? 2 : 5;
  area.value = editorText(type, value);
  const hint = {
    list: "One item per line.",
    weights: "One criterion per line, for example: sector: 20",
    dicts: "JSON format.",
    other: "JSON format, or text.",
  }[type];
  const box = el("div", undefined, "fvalue edit");
  const actions = el("div", undefined, "actions");
  actions.append(
    button("Save", () => act(async () => {
      let parsed;
      if (type === "other" && typeof value === "string") parsed = area.value;
      else parsed = parseEditor(type, area.value);
      await api("PUT", "/manual/fields", { path: `${section}.${field}`, value: parsed });
    }), "primary small"),
    button("Annulla", () => refresh(), "small"),
  );
  box.append(area);
  if (hint) box.append(el("p", hint, "hint"));
  box.append(actions);
  shown.replaceChildren();
  shown.hidden = true;
  side.hidden = true;
  row.append(box);
  area.focus();
}

// ---- Profile, versions, proposals -----------------------------------------------------------
function renderProfileInfo() {
  const profile = readStore(PROFILE_KEY);
  const info = $("profile-info");
  info.replaceChildren();
  if (profile && profile.name) {
    info.append(profile.name, el("span", ` · uploaded on ${profile.on}`, "muted"));
  } else {
    info.append(el("span", "No profile uploaded from this browser.", "muted"));
  }
}

function formatWhen(stamp) {
  return String(stamp).replace("T", " ").slice(0, 16);
}

async function loadVersions() {
  const list = $("versions");
  list.replaceChildren();
  $("version-view").hidden = true;
  const versions = await api("GET", "/manual/versions");
  for (const version of versions) {
    const who = AUTHORS[version.created_by] || String(version.created_by);
    const item = el("li");
    const label = el("span");
    label.append(el("strong", `Version ${version.version}`), el("br"));
    label.append(el("span", `${who} · ${formatWhen(version.created_at)}`, "muted"));
    item.append(label, button("View", () => showVersion(version.version), "small"));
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

function kv(label, value) {
  const row = el("div", undefined, "kv");
  row.append(el("span", label, "k"));
  const node = el("span", undefined, "v");
  if (typeof value === "string" && /^https?:\/\//i.test(value)) node.append(safeLink(value));
  else node.textContent = value;
  row.append(node);
  return row;
}

function plain(value) {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(plain).join(", ");
  if (value && typeof value === "object") {
    return Object.entries(value).map(([k, v]) => `${k} ${plain(v)}`).join(", ");
  }
  return String(value);
}

function proposalRows(type, payload) {
  const p = payload || {};
  if (type === "known_source") {
    return [
      ["Address", p.url],
      ["Zone", p.zone],
      ["Checked on", p.checked_on],
      ["Reading", p.reading_allowed ? "allowed" : "not allowed"],
    ];
  }
  if (type === "weights") {
    return [["Weights", plain(p.weights)], ["Source", p.source_ref]];
  }
  if (type === "decision") {
    return [["Date", p.on], ["Decision", p.text], ["Source", p.source_ref]];
  }
  if (type === "manual_change") {
    return [
      ["Field", fieldLabel(String(p.path))],
      ["New value", plain(p.value)],
      ["Reason", p.reason],
      ["Source", p.source_ref],
    ];
  }
  return Object.entries(p).map(([k, v]) => [k, plain(v)]);
}

async function loadProposals() {
  const box = $("proposals");
  box.replaceChildren();
  const proposals = await api("GET", "/manual/proposals");
  $("proposals-box").hidden = proposals.length === 0;
  for (const proposal of proposals) {
    const card = el("div", undefined, "card-mini");
    const head = el("div", undefined, "card-mini-head");
    head.append(
      el("strong", PROPOSAL_TITLES[proposal.type] || "Proposta"),
      el("span", String(proposal.type), "mono muted"),
    );
    card.append(head);
    for (const [label, value] of proposalRows(proposal.type, proposal.payload)) {
      if (value !== undefined && value !== null && value !== "") card.append(kv(label, String(value)));
    }
    const actions = el("div", undefined, "actions");
    actions.append(
      button("Confirm", () => act(() => api("POST", `/proposals/${proposal.id}/confirm`)), "primary"),
      button("Reject", () => act(() => api("POST", `/proposals/${proposal.id}/reject`))),
    );
    card.append(actions);
    box.append(card);
  }
}

// ---- Profile upload ------------------------------------------------------------------------------
async function readPdfAsBase64(file) {
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("The file cannot be read."));
    reader.readAsDataURL(file);
  });
  return url.slice(url.indexOf(",") + 1);
}

function pickFile(file) {
  pickedFile = file;
  $("file-name").textContent = file ? file.name : "";
}

async function createWithAi() {
  const url = $("profile-url").value.trim();
  const text = $("profile-text").value.trim();
  let body;
  let name;
  if (pickedFile) {
    body = { kind: "pdf", data: await readPdfAsBase64(pickedFile) };
    name = pickedFile.name;
  } else if (url) {
    body = { kind: "url", data: url };
    name = url;
  } else if (text) {
    body = { kind: "text", data: text };
    name = "pasted text";
  } else {
    throw new Error("Upload a PDF, give a web address or paste some text.");
  }
  writeStore(PROFILE_KEY, { name, on: new Date().toISOString().slice(0, 10) });
  busy = true;
  showView("reading");
  renderStatusList(lastState && lastState.manual, [], true);
  renderReading();
  try {
    await api("POST", "/manual/profile", body);
    uploading = false;
    skipChat = false;
    writeStore(CHAT_KEY, null);
    pickFile(null);
    $("profile-url").value = "";
    $("profile-text").value = "";
  } finally {
    busy = false;
  }
}

function openUpload() {
  uploading = true;
  refresh();
}

$("create-empty").addEventListener("click", (event) => {
  event.preventDefault();
  act(() => api("POST", "/manual"));
});
$("pick-file").addEventListener("click", () => $("profile-file").click());
$("profile-file").addEventListener("change", (event) => pickFile(event.target.files[0] || null));
const drop = $("drop");
drop.addEventListener("dragover", (event) => {
  event.preventDefault();
  drop.classList.add("over");
});
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  const file = event.dataTransfer.files[0];
  if (file) pickFile(file);
});
$("profile-go").addEventListener("click", () => act(createWithAi));
$("upload-cancel").addEventListener("click", () => {
  uploading = false;
  refresh();
});
$("upload-again").addEventListener("click", openUpload);
$("upload-again-chat").addEventListener("click", openUpload);
$("answer-go").addEventListener("click", () => act(answerQuestion));
$("answer-text").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) $("answer-go").click();
});
$("skip-chat").addEventListener("click", () => {
  skipChat = true;
  refresh();
});

refresh();
