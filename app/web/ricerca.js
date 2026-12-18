"use strict";
// Dashboard "Ricerca": shows the progress of the company search and sends the run commands.
// The page has no logic of its own: the buttons follow the `can` flags of the server, and the
// texts come from the status and the phase. Every server string goes into the page with
// textContent only; no link is built from API data.

const API = "/api";
const STORED_ID = "zonesSearchId"; // same key as zones.js: the search of this browser tab
const POLL_MS = 3000;
const UNKNOWN = "Stato sconosciuto";
const TEXT = {
  serverDown: "Server non raggiungibile: riprova.",
  badResponse: "Risposta del server non valida.",
  genericError: "Errore inatteso del server.",
  confirmCancel: "Annullare la ricerca? Le aziende già valutate restano.",
  idle: "Nessuna attività in corso.",
  working: "Sto lavorando.",
  noSkipped: "Nessun sito non letto.",
};
// Status labels by "status/phase"; a status alone is a fallback. Anything else is UNKNOWN.
const STATUS_LABELS = {
  "created/zones_selected": "Pronta a partire",
  "running/companies": "In corso",
  running: "In corso",
  "paused/interrupted": "Interrotta: puoi riprenderla",
  paused: "In pausa",
  cancelled: "Annullata",
  "done/companies_done": "Finita",
  "done/companies_partial": "Finita con qualche azienda da riprovare",
  failed: "Fallita",
};
const ZONE_LABELS = {
  searching: "in cerca",
  done: "fatta",
  error: "errore",
  selected: "da cercare",
};
// Why a site was not read, in Italian; an unknown reason is shown as "non letto".
const SKIP_LABELS = {
  blocked_by_robots: "vietato da robots.txt",
  blocked_by_list: "nella lista dei siti vietati",
  unreachable: "non raggiungibile",
  error: "errore",
};
const NO_COMMANDS = { run: false, pause: false, resume: false, cancel: false };

const $ = (id) => document.getElementById(id);

let searchId = null;
let requestSeq = 0; // a newer request makes older answers stale
let pending = 0; // requests of this page in flight: while any is, every button is off
let currentStatus = null; // status of the search on screen
let currentCan = NO_COMMANDS; // the commands the server allows now
let pollTimer = null;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function showError(message) {
  const box = $("error");
  box.textContent = message || "";
  box.hidden = !message;
}

function requestHeaders(hasBody) {
  const headers = { "X-ClaudeForce": "1" };
  if (hasBody) headers["Content-Type"] = "application/json";
  return headers;
}

async function api(method, path, body) {
  const options = { method, headers: requestHeaders(body !== undefined) };
  if (body !== undefined) options.body = JSON.stringify(body);
  let response;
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
    const error = new Error(data && typeof data.detail === "string" ? data.detail : TEXT.genericError);
    error.status = response.status;
    throw error;
  }
  if (data === null || typeof data !== "object") throw new Error(TEXT.badResponse);
  return data;
}

function isProgress(data) {
  return (
    typeof data.search === "object" && data.search !== null &&
    typeof data.can === "object" && data.can !== null &&
    typeof data.cost === "object" && data.cost !== null &&
    typeof data.counts === "object" && data.counts !== null &&
    Array.isArray(data.zones) && Array.isArray(data.skipped_sites)
  );
}

async function askProgress(method, path) {
  const data = await api(method, path);
  if (!isProgress(data)) throw new Error(TEXT.badResponse);
  return data;
}

function parseId(text) {
  if (!/^\d+$/.test(text)) return null;
  const id = Number(text);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

// The search to show: the one in the URL hash, else the one of this browser tab.
function storedSearchId() {
  const fromHash = /^#(.*)$/.exec(location.hash);
  const fromHashId = fromHash ? parseId(fromHash[1]) : null;
  if (fromHashId !== null) return fromHashId;
  return parseId(sessionStorage.getItem(STORED_ID) || "");
}

function rememberSearch(id) {
  searchId = id;
  sessionStorage.setItem(STORED_ID, String(id));
  history.replaceState(null, "", "#" + id);
}

function clearSearch() {
  searchId = null;
  sessionStorage.removeItem(STORED_ID);
  history.replaceState(null, "", location.pathname);
}

function nextRequest() {
  requestSeq += 1;
  return requestSeq;
}

function setBusy(on) {
  pending += on ? 1 : -1;
  refreshControls();
}

function stopPolling() {
  if (pollTimer !== null) clearTimeout(pollTimer);
  pollTimer = null;
}

// A running search is checked again every few seconds until the server stops it.
function schedulePoll(id) {
  stopPolling();
  pollTimer = setTimeout(() => {
    pollTimer = null;
    if (pending === 0) refresh(id, true);
  }, POLL_MS);
}

function showEmpty() {
  searchId = null;
  stopPolling();
  $("progress-box").hidden = true;
  $("counts-box").hidden = true;
  $("zones-box").hidden = true;
  $("skipped-box").hidden = true;
  $("empty").hidden = false;
}

// A 404 drops the search. Any other error stays on screen: after a failed command the progress
// is read again (the server state may have changed); after a failed read the polling goes on
// while the last known status is running.
function handleError(error, fromCommand) {
  if (error.status === 404) {
    stopPolling();
    clearSearch();
    showEmpty();
    showError(error.message);
    return;
  }
  showError(error.message);
  stopPolling();
  if (fromCommand) refresh(searchId, false);
  else if (currentStatus === "running") schedulePoll(searchId);
}

function statusLabel(search, can) {
  const key = `${search.status}/${search.phase}`;
  if (key === "failed/companies_error") {
    return can.resume === true ? "Fallita: puoi riprendere" : "Fallita";
  }
  if (Object.hasOwn(STATUS_LABELS, key)) return STATUS_LABELS[key];
  if (Object.hasOwn(STATUS_LABELS, search.status)) return STATUS_LABELS[search.status];
  return UNKNOWN;
}

function activityLine(status, zones) {
  if (status !== "running") return TEXT.idle;
  const names = zones.filter((zone) => zone.status === "searching").map((zone) => zone.name);
  return names.length > 0 ? `Cerca aziende in: ${names.join(", ")}` : TEXT.working;
}

function formatUsd(value) {
  return Number(value).toLocaleString("it-IT", {
    minimumFractionDigits: 4,
    maximumFractionDigits: 4,
  });
}

function renderZones(zones) {
  const list = $("zones");
  list.replaceChildren();
  for (const zone of zones) {
    const item = el("li");
    const label = Object.hasOwn(ZONE_LABELS, zone.status) ? ZONE_LABELS[zone.status] : UNKNOWN;
    item.append(el("strong", zone.name), " ", el("span", zone.country), ": ", el("span", label));
    list.append(item);
  }
  $("zones-box").hidden = zones.length === 0;
}

// The skipped urls are plain text: these sites must not be opened automatically.
function renderSkipped(skipped) {
  const list = $("skipped");
  list.replaceChildren();
  if (skipped.length === 0) {
    list.append(el("li", TEXT.noSkipped));
  }
  for (const site of skipped) {
    const item = el("li");
    const url = typeof site.url === "string" ? site.url : "";
    const reason = typeof site.reason === "string" ? site.reason : "";
    const label = Object.hasOwn(SKIP_LABELS, site.status) ? SKIP_LABELS[site.status] : "non letto";
    item.append(el("span", url), ` — ${label}`, reason ? ` (${reason})` : "");
    list.append(item);
  }
  $("skipped-box").hidden = false;
}

function show(data) {
  const { search, zones, counts, skipped_sites: skipped, cost, can } = data;
  $("empty").hidden = true;
  $("progress-box").hidden = false;
  currentStatus = search.status;
  currentCan = can;
  $("title").textContent = `${search.sector} (taglia ${search.size})`;
  $("status").textContent = statusLabel(search, can);
  $("activity").textContent = activityLine(search.status, zones);
  $("cost").textContent =
    `Costo: ${formatUsd(cost.cost_usd)} USD (${cost.calls} chiamate, ${cost.web_searches} ricerche web)`;
  $("count-found").textContent = String(counts.found);
  $("count-to-evaluate").textContent = String(counts.to_evaluate);
  $("count-contact-missing").textContent = String(counts.contact_missing);
  $("count-new").textContent = String(counts.new);
  $("count-evaluated").textContent = String(counts.evaluated || 0);
  $("counts-box").hidden = false;
  renderZones(zones);
  renderSkipped(skipped);
  if (search.status === "running") schedulePoll(searchId);
  else stopPolling();
  refreshControls();
}

// The one place that decides what can be clicked: nothing while a request is in flight.
function refreshControls() {
  const busy = pending > 0;
  const can = currentCan;
  $("run-go").disabled = busy || can.run !== true;
  $("pause-go").disabled = busy || can.pause !== true;
  $("resume-go").disabled = busy || can.resume !== true;
  $("cancel-go").disabled = busy || can.cancel !== true;
}

// Reads the progress. An answer that arrives after a newer request is ignored.
async function refresh(id, fromPoll) {
  const token = nextRequest();
  setBusy(true);
  try {
    const data = await askProgress("GET", `/searches/${id}/progress`);
    if (token === requestSeq) {
      if (fromPoll) showError("");
      show(data);
    }
  } catch (error) {
    if (token === requestSeq) handleError(error, false);
  } finally {
    setBusy(false);
  }
}

// Sends one run command (run, pause, resume, cancel) and shows the progress it answers.
async function command(name) {
  if (searchId === null || pending > 0) return;
  stopPolling();
  showError("");
  const token = nextRequest();
  setBusy(true);
  try {
    const data = await askProgress("POST", `/searches/${searchId}/${name}`);
    if (token === requestSeq) show(data);
  } catch (error) {
    if (token === requestSeq) handleError(error, true);
  } finally {
    setBusy(false);
  }
}

$("run-go").addEventListener("click", () => command("run"));
$("pause-go").addEventListener("click", () => command("pause"));
$("resume-go").addEventListener("click", () => command("resume"));
$("cancel-go").addEventListener("click", () => {
  if (window.confirm(TEXT.confirmCancel)) command("cancel");
});
window.addEventListener("pagehide", stopPolling);
// Back from the browser cache: the page is read again and the polling restarts if needed.
window.addEventListener("pageshow", (event) => {
  if (event.persisted && searchId !== null) refresh(searchId, false);
});
// A new search in the hash (digits only) replaces the one on screen.
window.addEventListener("hashchange", () => {
  const id = parseId(location.hash.replace(/^#/, ""));
  if (id === null || id === searchId) return;
  stopPolling();
  rememberSearch(id);
  refresh(id, false);
});

const initialId = storedSearchId();
if (initialId === null) {
  showEmpty();
} else {
  rememberSearch(initialId);
  refresh(initialId, false);
}
