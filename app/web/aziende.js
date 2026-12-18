"use strict";
// Dashboard "Aziende": the companies by band and the card of one company, read only. The page
// has no logic of its own: the server decides what each list holds and its order. Every server
// string goes into the page with textContent only; a link is made only from an http(s) address.

const API = "/api";
const TEXT = {
  serverDown: "Server non raggiungibile: riprova.",
  badResponse: "Risposta del server non valida.",
  genericError: "Errore inatteso del server.",
  empty: "Nessuna azienda in questo elenco.",
  cut: "L'elenco è tagliato: si vedono solo le prime aziende.",
  notEvaluated: "Non ancora valutata.",
  noContacts: "Nessun contatto pubblico trovato.",
  noSources: "Nessuna fonte.",
  evaluating: "Valutazione in corso: fatte {done}, ancora da valutare {left}.",
  waiting: "Aziende ancora da valutare: {left}. Ogni avvio ne valuta al massimo un certo numero.",
  allDone: "Tutte le aziende sono valutate.",
  noAgent: "La valutazione non è attiva: manca la chiave di Claude nel file .env.",
  noHistory: "Nessun cambio di stato.",
  noFeedback: "Nessun feedback.",
  excludedFinal: "Esclusa per sempre: non viene più riletta né valutata.",
  confirmExclude: "Conferma: escludi per sempre",
};
// What the user can do with a company, by status: [action, label, request body].
const OUTCOME_ACTIONS = [
  ["contacted", "Segna come contattata"],
  ["replied", "Ha risposto"],
  ["client", "È diventata cliente"],
];
const VERDICT_LABELS = { fit: "Adatta", not_fit: "Non adatta" };
const OUTCOME_LABELS = { contacted: "contattata", replied: "ha risposto", client: "cliente" };
// The lists, in the order of the tabs: [view of the server, label].
const TABS = [
  ["high", "Alta"],
  ["medium", "Media"],
  ["low", "Bassa"],
  ["minimal", "Minima"],
  ["to_evaluate", "Da valutare"],
  ["contacted", "Contattate"],
  ["contact_missing", "Senza contatto"],
  ["archived", "Archiviate"],
];
const BAND_LABELS = { high: "Alta", medium: "Media", low: "Bassa", minimal: "Minima" };
const STATUS_LABELS = {
  to_evaluate: "Con contatto",
  contact_missing: "Senza contatto",
  contacted: "Contattata",
  archived: "Archiviata",
  excluded: "Esclusa",
  new: "Da leggere",
};
const CONTACT_LABELS = {
  email: "Email",
  phone: "Telefono",
  form: "Modulo web",
  linkedin_page: "Pagina LinkedIn",
};
const UNKNOWN = "sconosciuto";
const POLL_MS = 3000;

const $ = (id) => document.getElementById(id);

let currentView = "high";
let listSeq = 0; // a newer list request makes older answers stale
let cardSeq = 0; // same for the card
let evalPending = 0; // evaluation requests in flight: while any is, the buttons are off
let evalRunning = false;
let evalAvailable = false;
let evalLeft = 0;
let pollTimer = null;
let actionPending = 0; // company actions in flight: while any is, the action buttons are off
let excludeArmed = null; // id of the company whose "exclude" button was clicked once
let shownCard = null; // the company shown in the card

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function label(table, key) {
  return Object.hasOwn(table, key) ? table[key] : UNKNOWN;
}

function showError(message) {
  const box = $("error");
  box.textContent = message || "";
  box.hidden = !message;
}

// The only place that makes a link: an http(s) address opens in a new tab, anything else is text.
function linkOrText(url, text) {
  const shown = text === undefined ? String(url) : text;
  let parsed = null;
  try {
    parsed = new URL(String(url));
  } catch (_) {
    parsed = null;
  }
  if (parsed === null || (parsed.protocol !== "http:" && parsed.protocol !== "https:")) {
    return el("span", shown);
  }
  const link = el("a", shown);
  link.href = parsed.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

async function request(method, path, body) {
  let response;
  const headers = { "X-ClaudeForce": "1" };
  const options = { method, headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  try {
    response = await fetch(API + path, options);
  } catch (_) {
    throw new Error(TEXT.serverDown);
  }
  let data = null;
  try {
    data = await response.json();
  } catch (_) {
    data = null;
  }
  if (!response.ok) {
    throw new Error(data && typeof data.detail === "string" ? data.detail : TEXT.genericError);
  }
  if (data === null || typeof data !== "object") throw new Error(TEXT.badResponse);
  return data;
}

const get = (path) => request("GET", path);

function stopPolling() {
  if (pollTimer !== null) clearTimeout(pollTimer);
  pollTimer = null;
}

function fill(text, values) {
  return text.replace("{done}", String(values.done)).replace("{left}", String(values.left));
}

function isEvaluation(data) {
  return typeof data.running === "boolean" && Number.isInteger(data.left);
}

function showEvaluation(data) {
  const wasRunning = evalRunning;
  evalRunning = data.running;
  evalAvailable = data.available === true;
  evalLeft = data.left;
  const done = Number.isInteger(data.done) ? data.done : 0;
  let text = TEXT.allDone;
  if (!evalAvailable) text = TEXT.noAgent;
  else if (evalRunning) text = fill(TEXT.evaluating, { done, left: data.left });
  else if (data.left > 0) text = fill(TEXT.waiting, { left: data.left });
  $("evaluate-status").textContent = text;
  $("evaluate-box").hidden = false;
  refreshEvaluateButtons();
  stopPolling();
  if (evalRunning) pollTimer = setTimeout(pollEvaluation, POLL_MS);
  if (wasRunning && !evalRunning) openList(currentView); // it just finished: show the result
}

// The one place that decides what can be clicked: nothing while a request is in flight.
function refreshEvaluateButtons() {
  const busy = evalPending > 0;
  $("evaluate-go").disabled = busy || !evalAvailable || evalRunning || evalLeft === 0;
  $("evaluate-stop").disabled = busy || !evalRunning;
}

async function evaluationCommand(method, path) {
  evalPending += 1;
  refreshEvaluateButtons();
  try {
    const data = await request(method, path);
    if (!isEvaluation(data)) throw new Error(TEXT.badResponse);
    showError("");
    showEvaluation(data);
  } catch (error) {
    showError(error.message);
  } finally {
    evalPending -= 1;
    refreshEvaluateButtons();
  }
}

function pollEvaluation() {
  pollTimer = null;
  if (evalPending === 0) evaluationCommand("GET", "/companies/evaluation");
  else pollTimer = setTimeout(pollEvaluation, POLL_MS);
}

function renderTabs(counts) {
  const box = $("tabs");
  box.replaceChildren();
  for (const [view, name] of TABS) {
    const n = counts && Number.isInteger(counts[view]) ? counts[view] : 0;
    const button = el("button", `${name} (${n})`);
    button.type = "button";
    button.setAttribute("aria-pressed", String(view === currentView));
    button.addEventListener("click", () => openList(view));
    box.append(button);
  }
}

function scoreText(company) {
  if (company.score === null || company.score === undefined) return "da valutare";
  return `${company.score}/100 (${label(BAND_LABELS, company.band)})`;
}

function renderList(companies, truncated) {
  const list = $("companies");
  list.replaceChildren();
  if (companies.length === 0) list.append(el("li", TEXT.empty));
  for (const company of companies) {
    const item = el("li");
    const open = el("button", company.name);
    open.type = "button";
    open.addEventListener("click", () => openCard(company.id));
    const place = [company.city, company.country].filter((x) => typeof x === "string" && x);
    item.append(open, ` — ${place.join(", ")} — ${scoreText(company)}`);
    list.append(item);
  }
  $("list-note").textContent = TEXT.cut;
  $("list-note").hidden = truncated !== true;
}

function isList(data) {
  return Array.isArray(data.companies) && typeof data.counts === "object" && data.counts !== null;
}

async function openList(view) {
  currentView = view;
  history.replaceState(null, "", "#" + view);
  const token = (listSeq += 1);
  showError("");
  try {
    const data = await get(`/companies?view=${encodeURIComponent(view)}`);
    if (!isList(data)) throw new Error(TEXT.badResponse);
    if (token !== listSeq) return;
    renderTabs(data.counts);
    renderList(data.companies, data.truncated);
  } catch (error) {
    if (token === listSeq) showError(error.message);
  }
}

function renderCard(company) {
  $("card-title").textContent = company.name;
  $("card-status").textContent = `Stato: ${label(STATUS_LABELS, company.status)}`;
  const place = [company.city, company.country].filter((x) => typeof x === "string" && x);
  $("card-place").textContent = `${place.join(", ")} — zona: ${company.zone}`;
  const site = $("card-website");
  site.replaceChildren(company.website ? linkOrText(company.website) : "Nessun sito noto.");

  const evaluation = company.evaluation;
  $("card-score").textContent = evaluation
    ? `Punteggio: ${evaluation.score}/100 — fascia ${label(BAND_LABELS, evaluation.band)}`
    : TEXT.notEvaluated;
  $("card-rationale").textContent = evaluation ? evaluation.rationale : "";
  const criteria = $("card-criteria");
  criteria.replaceChildren();
  for (const item of evaluation && Array.isArray(evaluation.criteria) ? evaluation.criteria : []) {
    criteria.append(el("li", `${item.name}: ${item.value}`));
  }
  $("card-meta").textContent = evaluation
    ? `Valutata il ${String(evaluation.created_at).slice(0, 10)} con ${evaluation.model}`
    : "";

  const contacts = $("card-contacts");
  contacts.replaceChildren();
  if (company.contacts.length === 0) contacts.append(el("li", TEXT.noContacts));
  for (const contact of company.contacts) {
    const item = el("li", `${label(CONTACT_LABELS, contact.type)}: `);
    const isUrl = contact.type === "form" || contact.type === "linkedin_page";
    item.append(isUrl ? linkOrText(contact.value) : el("span", contact.value));
    item.append(" (trovato in ", linkOrText(contact.page), ")");
    contacts.append(item);
  }
  const sources = $("card-sources");
  sources.replaceChildren();
  if (company.sources.length === 0) sources.append(el("li", TEXT.noSources));
  for (const url of company.sources) {
    const item = el("li");
    item.append(linkOrText(url));
    sources.append(item);
  }
  renderActions(company);
  renderFeedback(company.feedback);
  renderHistory(company.history);
  shownCard = company.id;
  $("card-box").hidden = false;
}

function actionButton(text, run) {
  const button = el("button", text);
  button.type = "button";
  button.disabled = actionPending > 0;
  button.addEventListener("click", run);
  return button;
}

function renderFeedback(feedback) {
  const box = $("card-feedback");
  box.replaceChildren();
  const rows = Array.isArray(feedback) ? feedback : [];
  if (rows.length === 0) box.append(el("li", TEXT.noFeedback));
  for (const row of rows) {
    const reason = row.reason ? ` — ${row.reason}` : "";
    box.append(el("li", `${String(row.at).slice(0, 10)}: ${label(VERDICT_LABELS, row.verdict)}${reason}`));
  }
}

function renderHistory(history) {
  const box = $("card-history");
  box.replaceChildren();
  if (!Array.isArray(history) || history.length === 0) box.append(el("li", TEXT.noHistory));
  for (const row of Array.isArray(history) ? history : []) {
    const outcome = row.outcome ? ` (${label(OUTCOME_LABELS, row.outcome)})` : "";
    const note = row.note ? ` — ${row.note}` : "";
    const from = row.from_status ? label(STATUS_LABELS, row.from_status) : "—";
    const when = String(row.at).slice(0, 10);
    box.append(el("li", `${when}: ${from} → ${label(STATUS_LABELS, row.to_status)}${outcome}${note}`));
  }
}

function renderActions(company) {
  const box = $("card-actions");
  box.replaceChildren();
  const id = company.id;
  const status = company.status;
  if (status === "excluded") {
    box.append(el("p", TEXT.excludedFinal));
    return;
  }
  if (status === "archived") {
    box.append(actionButton("Ripristina", () => runAction(id, "restore")));
  } else {
    for (const [outcome, text] of OUTCOME_ACTIONS) {
      if (status === "contacted" && outcome === "contacted") continue;
      if (status === "contacted" && company.outcome === outcome) continue;
      box.append(actionButton(text, () => runAction(id, "contact", { outcome })));
    }
    if (status === "contacted") {
      box.append(actionButton("Annulla contatto", () => runAction(id, "contact/undo")));
    }
    box.append(actionButton("Archivia", () => runAction(id, "archive")));
  }
  const armed = excludeArmed === id;
  box.append(
    actionButton(armed ? TEXT.confirmExclude : "Escludi per sempre", () => {
      if (excludeArmed !== id) {
        excludeArmed = id;
        renderActions(company);
      } else {
        excludeArmed = null;
        runAction(id, "exclude", {});
      }
    }),
  );
}

function sendFeedback(verdict) {
  if (shownCard === null) return;
  const reason = $("feedback-reason").value.trim();
  $("feedback-reason").value = "";
  runAction(shownCard, "feedback", { verdict, reason });
}

// The one place that changes a company: the server decides if the change is allowed.
async function runAction(id, action, body) {
  actionPending += 1;
  excludeArmed = null;
  const token = (cardSeq += 1);
  try {
    const data = await request("POST", `/companies/${encodeURIComponent(id)}/${action}`, body || {});
    if (!isCard(data)) throw new Error(TEXT.badResponse);
    showError("");
    actionPending -= 1;
    if (token === cardSeq) renderCard(data);
    openList(currentView); // the company moved to another list
    return;
  } catch (error) {
    showError(error.message);
  }
  actionPending -= 1;
  if (token === cardSeq && shownCard === id) openCard(id);
}

function isCard(data) {
  return (
    typeof data.name === "string" && Array.isArray(data.contacts) && Array.isArray(data.sources)
  );
}

async function openCard(id) {
  const token = (cardSeq += 1);
  showError("");
  try {
    const data = await get(`/companies/${encodeURIComponent(id)}`);
    if (!isCard(data)) throw new Error(TEXT.badResponse);
    if (token === cardSeq) renderCard(data);
  } catch (error) {
    if (token === cardSeq) showError(error.message);
  }
}

$("feedback-fit").addEventListener("click", () => sendFeedback("fit"));
$("feedback-not-fit").addEventListener("click", () => sendFeedback("not_fit"));
$("reload-go").addEventListener("click", () => openList(currentView));
$("evaluate-go").addEventListener("click", () => evaluationCommand("POST", "/companies/evaluation"));
$("evaluate-stop").addEventListener("click", () =>
  evaluationCommand("POST", "/companies/evaluation/stop"),
);
window.addEventListener("pagehide", stopPolling);

const fromHash = location.hash.replace(/^#/, "");
if (TABS.some(([view]) => view === fromHash)) currentView = fromHash;
renderTabs(null);
openList(currentView);
evaluationCommand("GET", "/companies/evaluation");
