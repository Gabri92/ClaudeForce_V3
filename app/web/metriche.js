"use strict";
// Dashboard "Metriche": numbers only, read only. Every server value goes into the page with
// textContent; the page makes no change request and has no logic beyond showing the numbers.

const API = "/api";
const TEXT = {
  serverDown: "Server non raggiungibile: riprova.",
  badResponse: "Risposta del server non valida.",
  genericError: "Errore inatteso del server.",
  noWeeks: "Ancora nessun esito annotato.",
  noFeedback: "Ancora nessun feedback.",
  none: "—",
  proposed: "Proposta creata: confermala o rifiutala nella pagina Manuale.",
  notEnough: "Feedback ancora pochi: servono almeno {needed} adatte e {needed} non adatte (ora {fit} e {not_fit}).",
  noChange: "I feedback non suggeriscono di cambiare i pesi.",
  noEvidence: "Nessun dato.",
};
const STATUS_LABELS = {
  new: "Da leggere",
  to_evaluate: "Con contatto",
  contact_missing: "Senza contatto",
  contacted: "Contattate",
  archived: "Archiviate",
  excluded: "Escluse",
};
const BAND_LABELS = {
  high: "Alta",
  medium: "Media",
  low: "Bassa",
  minimal: "Minima",
  none: "Non valutata",
};
const UNKNOWN = "sconosciuto";

const $ = (id) => document.getElementById(id);
let loadSeq = 0; // a newer request makes older answers stale

function el(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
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

function num(value) {
  return Number.isFinite(value) ? String(value) : TEXT.none;
}

async function request(method, path) {
  let response;
  const headers = method === "GET" ? {} : { "X-ClaudeForce": "1" };
  try {
    response = await fetch(API + path, { method, headers });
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

function fillList(id, lines) {
  const list = $(id);
  list.replaceChildren();
  for (const line of lines) list.append(el("li", line));
}

function fillTable(id, head, rows, emptyText) {
  const table = $(id);
  table.replaceChildren();
  if (rows.length === 0) {
    table.append(el("caption", emptyText));
    return;
  }
  const first = el("tr");
  for (const cell of head) first.append(el("th", cell));
  table.append(first);
  for (const row of rows) {
    const line = el("tr");
    for (const cell of row) line.append(el("td", cell));
    table.append(line);
  }
}

function render(data) {
  const funnel = data.funnel;
  const rate = Number.isFinite(funnel.reply_rate)
    ? `${Math.round(funnel.reply_rate * 100)}%`
    : TEXT.none;
  fillList("funnel", [
    `Contattate: ${num(funnel.contacted)}`,
    `Hanno risposto: ${num(funnel.replied)}`,
    `Diventate clienti: ${num(funnel.client)}`,
    `Tasso di risposta (risposte e clienti sulle contattate): ${rate}`,
  ]);
  const weeks = Array.isArray(data.weeks) ? data.weeks : [];
  fillTable(
    "weeks",
    ["Settimana dal", "Contattate", "Hanno risposto", "Clienti"],
    weeks.map((w) => [String(w.week), num(w.contacted), num(w.replied), num(w.client)]),
    TEXT.noWeeks,
  );
  const feedback = data.feedback && typeof data.feedback === "object" ? data.feedback : {};
  const bands = [...(Array.isArray(data.bands) ? data.bands : []), "none"];
  const rows = bands
    .filter((band) => Object.hasOwn(feedback, band))
    .map((band) => [label(BAND_LABELS, band), num(feedback[band].fit), num(feedback[band].not_fit)]);
  fillTable("feedback", ["Fascia", "Adatte", "Non adatte"], rows, TEXT.noFeedback);
  const statuses = data.statuses && typeof data.statuses === "object" ? data.statuses : {};
  fillList(
    "statuses",
    Object.keys(statuses)
      .sort()
      .map((status) => `${label(STATUS_LABELS, status)}: ${num(statuses[status])}`),
  );
  const costs = data.costs;
  fillList("costs", [
    `Ricerche: ${num(costs.searches)}`,
    `Aziende valutate: ${num(costs.evaluated)}`,
    `Chiamate a Claude: ${num(costs.calls)}, ricerche web: ${num(costs.web_searches)}`,
    `Costo totale: ${Number.isFinite(costs.cost_usd) ? costs.cost_usd.toFixed(2) : TEXT.none} $`,
  ]);
}

function isMetrics(data) {
  return (
    typeof data.funnel === "object" &&
    data.funnel !== null &&
    typeof data.costs === "object" &&
    data.costs !== null
  );
}

async function load() {
  const token = (loadSeq += 1);
  showError("");
  try {
    const data = await get("/metrics");
    if (!isMetrics(data)) throw new Error(TEXT.badResponse);
    if (token === loadSeq) render(data);
  } catch (error) {
    if (token === loadSeq) showError(error.message);
  }
}

function isCalibration(data) {
  return typeof data.proposed === "boolean" && typeof data.counts === "object" && data.counts !== null;
}

function showCalibration(data) {
  let text = TEXT.proposed;
  if (!data.proposed) {
    text = data.reason === "not_enough" ? TEXT.notEnough : TEXT.noChange;
    text = text
      .replaceAll("{needed}", String(data.needed))
      .replace("{fit}", String(data.counts.fit))
      .replace("{not_fit}", String(data.counts.not_fit));
  }
  $("calibrate-result").textContent = text;
  const evidence = Array.isArray(data.evidence) ? data.evidence : [];
  const current = data.current && typeof data.current === "object" ? data.current : {};
  const proposed = data.weights && typeof data.weights === "object" ? data.weights : {};
  fillTable(
    "calibrate-evidence",
    ["Criterio", "Media adatte", "Media non adatte", "Peso ora", "Peso proposto"],
    evidence.map((row) => [
      String(row.criterion),
      num(Math.round(row.fit_mean)),
      num(Math.round(row.not_fit_mean)),
      num(current[row.criterion]),
      num(proposed[row.criterion]),
    ]),
    TEXT.noEvidence,
  );
}

let calibrating = false;
async function calibrate() {
  if (calibrating) return;
  calibrating = true;
  $("calibrate-go").disabled = true;
  showError("");
  try {
    const data = await request("POST", "/metrics/calibration");
    if (!isCalibration(data)) throw new Error(TEXT.badResponse);
    showCalibration(data);
  } catch (error) {
    showError(error.message);
  }
  calibrating = false;
  $("calibrate-go").disabled = false;
}

$("calibrate-go").addEventListener("click", calibrate);
$("reload-go").addEventListener("click", load);
load();
