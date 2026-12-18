"use strict";
// Dashboard of the zones: calls the API and draws the answers. Every server or web string goes
// into the page with textContent only; a link is built only for an http(s) address.

const API = "/api";
const STORED_ID = "zonesSearchId";
const POLL_MS = 3000;
const TEXT = {
  running: "Searching the web, it may take a minute…",
  failed: "Search failed: start a new one.",
  noZones: "No zone found: change the sector or size and start a new search.",
  notSearched: "The zones of this search have not been searched yet.",
  choose: "Choose one or more of the proposed zones.",
  missingInput: "Choose the sector and at least one size band.",
  oldSector: "Previous search with a free-text sector: choose a sector from the list.",
  optionsFailed: "Cannot load the options: try again.",
  serverDown: "Server not reachable: try again.",
  badResponse: "Invalid response from the server.",
  genericError: "Unexpected server error.",
};

const $ = (id) => document.getElementById(id);

let searchId = null;
let requestSeq = 0; // a newer request makes older answers stale
let loading = false; // a request of this page is in flight
let currentFinding = false; // the zones are being searched: the only wait of this page
let editable = false; // zones can be chosen (search created, zones proposed)
let pollTimer = null;
let optionsLoaded = false; // the sector and size options came from the server

function chosenSector() {
  return $("sector").value;
}

function sizeBoxes() {
  return [...$("size-bands").querySelectorAll("input")];
}

function chosenSizes() {
  return sizeBoxes().filter((box) => box.checked).map((box) => box.value);
}

// Shows the parameters of a loaded search; a value that is not an option leaves the field empty.
function fillSearchForm(search) {
  const select = $("sector");
  const known = [...select.options].some((o) => o.value === search.sector);
  select.value = known ? search.sector : "";
  $("form-hint").textContent = known ? "" : TEXT.oldSector;
  $("form-hint").hidden = known;
  const bands = String(search.size).split(", ");
  for (const box of sizeBoxes()) Object.assign(box, { checked: bands.includes(box.value) });
  refreshControls();
}

// Returns true when the options are on the page. Called again by "Riprova".
async function loadOptions() {
  optionsLoaded = false;
  $("sector").replaceChildren($("sector").options[0]);
  $("size-bands").replaceChildren();
  try {
    const options = await api("GET", "/taxonomy");
    for (const name of options.sectors) {
      const option = el("option", name);
      option.value = name;
      $("sector").append(option);
    }
    for (const band of options.size_bands) {
      const box = el("input");
      box.type = "checkbox";
      box.value = band;
      box.addEventListener("change", refreshControls);
      const label = el("label");
      label.append(box, band);
      $("size-bands").append(label);
    }
    optionsLoaded = true;
  } catch (_) {
    showError(TEXT.optionsFailed);
  }
  $("options-retry").hidden = optionsLoaded;
  refreshControls();
  return optionsLoaded;
}

// The options come first: a loaded search is shown by choosing among them. If they fail, the
// error stays on screen (no stored search is loaded over it) until "Riprova" works.
async function start() {
  if (!(await loadOptions())) return;
  showError("");
  const id = storedSearchId();
  if (id !== null) loadSearch(id).catch(handleLoadError);
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function showError(message, withManualLink = false) {
  const box = $("error");
  box.textContent = message || "";
  if (message && withManualLink) {
    const link = el("a", "Open the Manual");
    link.setAttribute("href", "manual.html");
    box.append(" ", link);
  }
  box.hidden = !message;
}

function showErrorFrom(error) {
  showError(error.message, error.incomplete === true);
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
    // Only an incomplete Manual answers 409 with the list of missing fields.
    error.incomplete = response.status === 409 && data !== null && Array.isArray(data.missing);
    throw error;
  }
  if (data === null || typeof data !== "object") throw new Error(TEXT.badResponse);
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

// Loads a search. An answer that arrives after a newer request is ignored.
async function loadSearch(id, fillForm = true) {
  const token = nextRequest();
  let data;
  try {
    data = await api("GET", `/searches/${id}/zones`);
  } catch (error) {
    if (token === requestSeq) throw error;
    return;
  }
  if (token !== requestSeq) return;
  rememberSearch(id);
  if (fillForm) {
    fillSearchForm(data.search);
  }
  show(data);
}

// Loads the search again after a failure, keeping the first error on screen.
async function loadQuietly(id) {
  try {
    await loadSearch(id);
  } catch (_) {
    // The first error is already shown.
  }
}

function handleLoadError(error) {
  if (error.status === 404) clearSearch();
  stopPolling();
  showErrorFrom(error);
}

function stopPolling() {
  if (pollTimer !== null) clearTimeout(pollTimer);
  pollTimer = null;
}

// A running search is checked again every few seconds until the server finishes it.
function schedulePoll(id) {
  stopPolling();
  pollTimer = setTimeout(() => {
    pollTimer = null;
    loadSearch(id, false).catch(handleLoadError);
  }, POLL_MS);
}

// True when the zones are chosen and the companies come next (any status of those phases).
function inCompanyPhase(search) {
  return typeof search.phase === "string" &&
    (search.phase === "zones_selected" || search.phase.startsWith("companies"));
}

// Only the zone search is waited for on this page; the companies have their own page.
function isFindingZones(search) {
  return search.status === "running" && search.phase === "finding_zones";
}

function statusText(search, zones) {
  if (isFindingZones(search)) return TEXT.running;
  if (search.status === "failed") return search.phase === "no_zones" ? TEXT.noZones : TEXT.failed;
  if (search.phase === "zones_proposed") return TEXT.choose;
  return zones.length === 0 ? TEXT.notSearched : TEXT.choose;
}

// In the company phases the status gives the count and always the link to the Ricerca page.
function renderStatus(search, zones) {
  const box = $("status");
  const id = Number(search.id);
  if (!inCompanyPhase(search) || !Number.isSafeInteger(id)) {
    box.textContent = statusText(search, zones);
    return;
  }
  const chosen = zones.filter((zone) => zone.status === "selected").length;
  const link = el("a", "Go to the search");
  link.setAttribute("href", `search.html#${id}`);
  box.replaceChildren(el("span", `Chosen zones: ${chosen}. `), link);
}

function formatUsd(value) {
  return Number(value).toLocaleString("en-US", {
    minimumFractionDigits: 4,
    maximumFractionDigits: 4,
  });
}

function show(data) {
  const { search, zones, cost } = data;
  currentFinding = isFindingZones(search);
  renderStatus(search, zones);
  $("cost").textContent =
    `Cost: ${formatUsd(cost.cost_usd)} USD (${cost.calls} calls, ${cost.web_searches} web searches)`;
  renderZones(search, zones);
  $("waiting").hidden = !currentFinding;
  if (currentFinding) schedulePoll(search.id);
  else stopPolling();
  refreshControls();
}

function hostOf(url) {
  try {
    return new URL(url).host;
  } catch (_) {
    return "";
  }
}

function sourceList(sources) {
  const list = el("ul", undefined, "sources");
  for (const source of sources) {
    const url = typeof source.url === "string" ? source.url : "";
    const item = el("li");
    if (/^https?:\/\//.test(url)) {
      const link = el("a", source.title || hostOf(url) || url);
      link.setAttribute("href", url);
      link.setAttribute("target", "_blank");
      link.setAttribute("rel", "noopener noreferrer");
      item.append(link);
    } else {
      item.append(el("span", source.title || "Source"));
    }
    list.append(item);
  }
  return list;
}

function zoneRow(zone) {
  const box = el("input");
  box.type = "checkbox";
  box.value = String(zone.id);
  box.checked = zone.status === "selected";
  box.addEventListener("change", refreshControls);
  const title = el("span", undefined, "title");
  title.append(el("strong", zone.name), " ", el("span", zone.country, "pill flat"));
  const body = el("span", undefined, "body");
  const sources = el("span", undefined, "sources-line");
  sources.append("Fonti: ", sourceList(zone.sources));
  body.append(title, el("span", zone.reason, "reason"), sources);
  const label = el("label", undefined, "zone-card");
  label.append(box, body);
  return label;
}

function renderZones(search, zones) {
  const box = $("zones");
  box.replaceChildren();
  editable = search.status === "created" && zones.length > 0;
  const fieldset = el("fieldset");
  fieldset.append(el("legend", "Proposed zones"));
  for (const zone of zones) fieldset.append(zoneRow(zone));
  box.append(fieldset);
  $("zones-box").hidden = zones.length === 0;
  $("confirm-go").hidden = !editable;
}

// The one place that decides what can be clicked: nothing while busy or running.
function refreshControls() {
  const busy = loading || currentFinding;
  $("search-go").disabled = busy || !optionsLoaded || !chosenSector() || chosenSizes().length === 0;
  const boxes = $("zones").querySelectorAll("input");
  for (const box of boxes) box.disabled = busy || !editable;
  const anyChecked = $("zones").querySelectorAll("input:checked").length > 0;
  $("confirm-go").disabled = busy || !editable || !anyChecked;
}

function setLoading(on) {
  loading = on;
  refreshControls();
}

async function searchZones() {
  showError("");
  const sector = chosenSector();
  const sizes = chosenSizes();
  if (!optionsLoaded || !sector || sizes.length === 0) {
    showError(TEXT.missingInput);
    return;
  }
  if (loading || currentFinding) return;
  stopPolling();
  const token = nextRequest();
  setLoading(true);
  $("status").textContent = TEXT.running;
  let created = null;
  try {
    created = await api("POST", "/searches", { sector, sizes });
    rememberSearch(created.id);
    const data = await api("POST", `/searches/${created.id}/zones/find`);
    if (token === requestSeq) show(data);
  } catch (error) {
    if (token === requestSeq) {
      showErrorFrom(error);
      if (created !== null) await loadQuietly(created.id);
    }
  } finally {
    setLoading(false);
  }
}

async function confirmZones() {
  showError("");
  if (searchId === null || loading) return;
  const zoneIds = [...$("zones").querySelectorAll("input:checked")].map((box) => Number(box.value));
  const token = nextRequest();
  setLoading(true);
  try {
    const data = await api("PUT", `/searches/${searchId}/zones/selection`, { zone_ids: zoneIds });
    if (token === requestSeq) show(data);
  } catch (error) {
    if (token === requestSeq) showErrorFrom(error);
  } finally {
    setLoading(false);
  }
}

$("sector").addEventListener("change", refreshControls);
$("search-go").addEventListener("click", searchZones);
$("confirm-go").addEventListener("click", confirmZones);
window.addEventListener("pagehide", stopPolling);

$("options-retry").addEventListener("click", start);
start();
