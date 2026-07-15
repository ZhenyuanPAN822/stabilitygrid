import { api, ApiError } from "./api.js";
import { renderMatrix, renderNetwork, renderTimeline } from "./charts.js";
import { downloadJson, downloadText, safeFilename } from "./export.js";
import { compact, number, percent, PROVIDERS, state } from "./state.js";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
let previewTimer = null;

function toast(message, error = false) {
  const item = document.createElement("div");
  item.className = `toast${error ? " is-error" : ""}`;
  item.textContent = message;
  $("#toastRegion").append(item);
  setTimeout(() => item.remove(), 4600);
}

function showError(error, fallback = "The operation failed.") {
  if (error?.name === "AbortError") return;
  const message = error instanceof ApiError ? `${error.type.toUpperCase()}: ${error.message}` : error?.message || fallback;
  toast(message, true);
}

function text(tag, value, className = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = value ?? "";
  return element;
}

function updateClock() {
  $("#clock").textContent = new Date().toLocaleTimeString([], { hour12: false });
}

function activateRail() {
  const sections = $$(".workspace-section");
  const observer = new IntersectionObserver((entries) => {
    const active = entries.filter((entry) => entry.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
    if (!active) return;
    $$(".rail-step").forEach((item) => item.classList.toggle("is-active", item.dataset.section === active.target.id));
  }, { rootMargin: "-20% 0px -55% 0px", threshold: [0.05, 0.2, 0.45] });
  sections.forEach((section) => observer.observe(section));
}

async function initialize() {
  updateClock();
  setInterval(updateClock, 1000);
  activateRail();
  bindEvents();
  updateRangeLabels();
  try {
    const [health, fixturePayload, taskPayload] = await Promise.all([api.health(), api.fixtures(), api.tasks()]);
    $("#engineStatus").textContent = `READY · ${health.fixture_count} FIELDS`;
    state.fixtures = fixturePayload.fixtures || [];
    renderFixtureList();
    renderHistory(taskPayload.tasks || []);
    const preferred = state.fixtures.find((item) => item.id === "regional_bank_web") || state.fixtures[0];
    if (preferred) await loadFixture(preferred.id);
  } catch (error) {
    $("#engineStatus").textContent = "ENGINE ERROR";
    showError(error, "Could not initialize the local engine.");
  }
}

function bindEvents() {
  $("#institutionsFile").addEventListener("change", (event) => loadLocalFile(event, "institutionsCsv"));
  $("#exposuresFile").addEventListener("change", (event) => loadLocalFile(event, "exposuresCsv"));
  $("#scenarioFile").addEventListener("change", (event) => loadLocalFile(event, "scenario"));
  $("#scenarioJson").addEventListener("input", () => { state.source.id = "upload"; updateSourceReady(); });
  ["#severity", "#runoff", "#funding", "#haircut"].forEach((selector) => $(selector).addEventListener("input", updateRangeLabels));
  $("#runButton").addEventListener("click", runAnalysis);
  $("#rerunButton").addEventListener("click", runAnalysis);
  $("#cancelRunButton").addEventListener("click", () => state.runController?.abort());
  $("#providerButton").addEventListener("click", openProvider);
  $("#configureProvider").addEventListener("click", openProvider);
  $("#providerPresets").addEventListener("click", selectProviderPreset);
  $("#toggleKey").addEventListener("click", toggleKey);
  $("#testProvider").addEventListener("click", testProvider);
  $("#saveProvider").addEventListener("click", saveProvider);
  $("#generateBrief").addEventListener("click", generateBrief);
  $("#retryAi").addEventListener("click", generateBrief);
  $("#cancelAi").addEventListener("click", cancelAiJob);
  $("#refreshAiPreview").addEventListener("click", () => refreshAiPreview(true));
  $("#qualitativeNotes").addEventListener("input", () => {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(() => { if (state.analysis) refreshAiPreview(false); }, 350);
  });
  $("#historyButton").addEventListener("click", openHistory);
  $("#closeHistory").addEventListener("click", closeHistory);
  $("#drawerScrim").addEventListener("click", closeHistory);
  $("#exportMarkdown").addEventListener("click", exportMarkdown);
  $("#exportRecord").addEventListener("click", exportRecord);
  $("#exportAnalysis").addEventListener("click", exportAnalysis);
}

function renderFixtureList() {
  const list = $("#fixtureList");
  list.replaceChildren();
  $("#fixtureCount").textContent = String(state.fixtures.length).padStart(2, "0");
  state.fixtures.forEach((fixture, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "fixture-item";
    button.dataset.id = fixture.id;
    const code = text("span", String(index + 1).padStart(2, "0"));
    const copy = document.createElement("div");
    copy.append(text("b", fixture.name), text("small", fixture.description));
    button.append(code, copy, text("i", "→"));
    button.addEventListener("click", () => loadFixture(fixture.id));
    list.append(button);
  });
}

async function loadFixture(id) {
  try {
    const fixture = await api.fixture(id);
    const meta = state.fixtures.find((item) => item.id === id);
    state.source = {
      id,
      name: meta?.name || fixture.scenario?.name || id,
      institutionsCsv: fixture.institutionsCsv,
      exposuresCsv: fixture.exposuresCsv,
      scenario: fixture.scenario,
    };
    state.taskId = "";
    state.analysis = null;
    $$(".fixture-item").forEach((item) => item.classList.toggle("is-active", item.dataset.id === id));
    $("#sourceTitle").textContent = state.source.name;
    $("#scenarioJson").value = JSON.stringify(fixture.scenario, null, 2);
    $("#institutionsMeta").textContent = `${csvRows(fixture.institutionsCsv)} institutions loaded`;
    $("#exposuresMeta").textContent = `${csvRows(fixture.exposuresCsv)} directed claims loaded`;
    $("#scenarioMeta").textContent = fixture.scenario.name;
    syncControls(fixture.scenario);
    updateSourceReady();
    clearRenderedRun();
    toast(`Loaded exercise: ${state.source.name}`);
  } catch (error) {
    showError(error, "Could not load fixture.");
  }
}

function csvRows(value) {
  return Math.max(0, String(value || "").trim().split(/\r?\n/).length - 1);
}

async function loadLocalFile(event, key) {
  const file = event.target.files?.[0];
  if (!file) return;
  try {
    const value = await file.text();
    state.source.id = "upload";
    state.source.name = "Uploaded system field";
    state.taskId = "";
    state.analysis = null;
    if (key === "scenario") {
      const parsed = JSON.parse(value);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Scenario JSON must be an object.");
      state.source.scenario = parsed;
      $("#scenarioJson").value = JSON.stringify(parsed, null, 2);
      $("#scenarioMeta").textContent = parsed.name || file.name;
      syncControls(parsed);
    } else {
      state.source[key] = value;
      const target = key === "institutionsCsv" ? "#institutionsMeta" : "#exposuresMeta";
      $(target).textContent = `${csvRows(value)} rows · ${file.name}`;
    }
    $$(".fixture-item").forEach((item) => item.classList.remove("is-active"));
    $("#sourceTitle").textContent = state.source.name;
    updateSourceReady();
    clearRenderedRun();
  } catch (error) {
    showError(error, `Could not load ${file.name}.`);
  }
}

function updateSourceReady() {
  let scenario = null;
  try { scenario = JSON.parse($("#scenarioJson").value); } catch { scenario = null; }
  const ready = Boolean(state.source.institutionsCsv && state.source.exposuresCsv && scenario);
  $("#sourceState").textContent = ready ? "FIELD READY" : "INCOMPLETE";
  $("#sourceState").classList.toggle("is-ready", ready);
  $("#runButton").disabled = !ready;
  const quality = $("#inputQuality");
  quality.querySelector("span").textContent = ready ? "●  THREE INPUT CHANNELS LOCKED" : "○  INPUT CHANNEL INCOMPLETE";
  quality.querySelector("p").textContent = ready ? `${csvRows(state.source.institutionsCsv)} nodes · ${csvRows(state.source.exposuresCsv)} claims · ${scenario.name || "scenario"}` : "Load institutions.csv, exposures.csv, and a valid scenario JSON object.";
}

function syncControls(scenario) {
  const set = (selector, value) => {
    const input = $(selector);
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return;
    input.value = String(Math.min(Number(input.max), Math.max(Number(input.min), numeric)));
  };
  set("#severity", scenario.severity ?? 1);
  set("#runoff", scenario.deposit_runoff_rate ?? .1);
  set("#funding", scenario.wholesale_funding_withdrawal ?? .24);
  set("#haircut", scenario.fire_sale_haircut ?? .16);
  updateRangeLabels();
}

function updateRangeLabels() {
  $("#severityOut").textContent = `${Number($("#severity").value).toFixed(2)}×`;
  $("#runoffOut").textContent = percent($("#runoff").value);
  $("#fundingOut").textContent = percent($("#funding").value);
  $("#haircutOut").textContent = percent($("#haircut").value);
}

function currentOverrides() {
  return {
    severity: Number($("#severity").value),
    deposit_runoff_rate: Number($("#runoff").value),
    wholesale_funding_withdrawal: Number($("#funding").value),
    fire_sale_haircut: Number($("#haircut").value),
  };
}

function setRunProgress(active, progress = 0, phase = "STAGING") {
  $("#runProgress").hidden = !active;
  $("#cancelRunButton").hidden = !active;
  $("#runButton").disabled = active;
  $("#runProgressBar").value = progress;
  $("#runPercent").textContent = `${Math.round(progress)}%`;
  $("#runPhase").textContent = phase;
}

function beginRunProgress() {
  let progress = 4;
  const phases = [
    [22, "NORMALIZING BALANCE SHEETS"],
    [45, "APPLYING SOLVENCY + LIQUIDITY SHOCK"],
    [66, "TRACING ITERATIVE DEFAULT CASCADE"],
    [82, "SEARCHING REVERSE-STRESS BOUNDARY"],
    [89, "ISSUING SYSTEM ACTIONS"],
  ];
  setRunProgress(true, progress, "CHECKPOINTING SOURCE FIELD");
  state.runTimer = setInterval(() => {
    progress = Math.min(89, progress + 1.8);
    const phase = phases.find(([limit]) => progress <= limit)?.[1] || phases.at(-1)[1];
    setRunProgress(true, progress, phase);
  }, 110);
}

async function runAnalysis() {
  let scenario;
  try {
    scenario = JSON.parse($("#scenarioJson").value);
    if (!scenario || typeof scenario !== "object" || Array.isArray(scenario)) throw new Error("Scenario JSON must be an object.");
  } catch (error) {
    showError(error, "Scenario JSON is invalid.");
    return;
  }
  if (!state.source.institutionsCsv || !state.source.exposuresCsv) {
    toast("Load both CSV files before running.", true);
    return;
  }
  state.source.scenario = scenario;
  state.runController = new AbortController();
  beginRunProgress();
  try {
    if (!state.taskId) {
      const task = await api.createTask(`${scenario.name || state.source.name} · ${new Date().toLocaleString()}`);
      state.taskId = task.id;
    }
    const analysis = await api.analyze({
      taskId: state.taskId,
      sourceName: state.source.name,
      institutionsCsv: state.source.institutionsCsv,
      exposuresCsv: state.source.exposuresCsv,
      scenario,
      scenarioOverrides: currentOverrides(),
    }, state.runController.signal);
    clearInterval(state.runTimer);
    setRunProgress(true, 100, "SYSTEM MAP COMPLETE");
    state.analysis = analysis;
    renderAnalysis();
    await refreshHistory();
    setTimeout(() => setRunProgress(false), 650);
    toast(`Run complete · ${analysis.result.system.default_count} defaults · stability ${analysis.result.system.stability_index}/100`);
  } catch (error) {
    clearInterval(state.runTimer);
    setRunProgress(false);
    if (error?.name === "AbortError") toast("Local view cancelled. The server checkpoint may finish in the archive.");
    else showError(error, "System stress failed.");
  } finally {
    state.runController = null;
  }
}

function clearRenderedRun() {
  $("#emptyMap").hidden = false;
  $("#results").hidden = true;
  $("#ordersEmpty").hidden = false;
  $("#ordersContent").hidden = true;
  $("#generateBrief").disabled = true;
  $("#briefContent").hidden = true;
  $("#briefEmpty").hidden = false;
  state.aiPreviewFingerprint = "";
  $("#aiEvidencePreview").textContent = "NO COMPLETED RUN";
  $("#aiEvidenceDisclosure").textContent = "Complete a deterministic run to inspect the exact payload. Raw source tables and credentials are excluded.";
  $("#providerConsent").checked = false;
}

function renderAnalysis() {
  const analysis = state.analysis;
  if (!analysis) return;
  const result = analysis.result;
  const system = result.system;
  $("#emptyMap").hidden = true;
  $("#results").hidden = false;
  $("#resultScenario").textContent = result.scenario.name;
  $("#resultMeta").textContent = `${analysis.imported.quality.institution_count} institutions · ${analysis.imported.quality.exposure_count} edges · ${analysis.imported.quality.confidence.toUpperCase()} STRUCTURAL COVERAGE`;
  $("#decisionBadge").querySelector("b").textContent = analysis.system_action_plan.decision;
  $("#metricStability").textContent = number(system.stability_index, 1);
  $("#metricDefaults").textContent = String(system.default_count).padStart(2, "0");
  $("#metricRounds").textContent = `${system.cascade_rounds} cascade rounds${system.cascade_truncated ? " · TRUNCATED" : ""}`;
  $("#metricLoss").textContent = percent(system.equity_loss_pct);
  $("#metricLossAmount").textContent = `${compact(system.total_loss)} ${result.scenario.currency}`;
  $("#metricGap").textContent = compact(system.unresolved_liquidity_gap);
  $("#metricCurrency").textContent = result.scenario.currency;
  $("#metricAmplification").textContent = `${number(system.loss_amplification, 2)}×`;
  $("#metricReverse").textContent = analysis.reverse_stress.found ? `${number(analysis.reverse_stress.threshold_severity, 3)}×` : "> MAX";
  const inspect = renderNodeReadout;
  renderNetwork($("#networkChart"), analysis, inspect);
  renderMatrix($("#matrixChart"), analysis, inspect);
  renderTimeline($("#cascadeTimeline"), analysis);
  $("#cascadeState").textContent = system.cascade_truncated
    ? `TRUNCATED / UNPROCESSED ${(system.unprocessed_defaults || []).join(", ") || "DEFAULTS"}`
    : system.default_count ? `${system.default_count} DEFAULTS / ${system.cascade_rounds} ROUNDS / CONVERGED` : "CASCADE CONTAINED / CONVERGED";
  renderReverse(analysis.reverse_stress);
  renderInstitutionRows(result.institutions, result.scenario.currency);
  renderActions(analysis);
  $("#generateBrief").disabled = false;
  refreshAiPreview(false);
}

function renderNodeReadout(row, centrality = {}) {
  $("#nodeReadout").querySelector("span").textContent = `${row.id} / ${String(row.status).toUpperCase().replaceAll("_", " ")}`;
  $("#nodeReadout").querySelector("b").textContent = `${row.name} · capital ${percent(row.capital_ratio)} · liquidity ${number(row.liquidity_ratio, 2)}× · total loss ${compact(row.loss_total)} · systemic score ${number(centrality.systemic_score || 0, 4)}`;
}

function renderReverse(reverse) {
  const value = reverse.found ? Number(reverse.threshold_severity) : null;
  $("#reverseValue").textContent = value == null ? "> MAX" : value.toFixed(3);
  const needle = $("#thresholdNeedle");
  needle.className = value == null || value > 2.5 ? "is-high" : value > 1 ? "is-mid" : "is-low";
  const details = $("#reverseDetails");
  details.replaceChildren();
  const entries = reverse.found ? [
    ["LAST SAFE", reverse.last_safe ? `${number(reverse.last_safe.severity, 3)}×` : "NONE / BASELINE BREACH"],
    ["FIRST BREACH", `${number(reverse.first_breach.severity, 3)}×`],
    ["BINDING", (reverse.binding_institutions || []).join(", ") || "—"],
    ["PRECISION", number(reverse.precision, 8)],
  ] : [
    ["SEARCH MAX", `${number(reverse.searched_range?.[1], 2)}×`],
    ["DEFAULTS", reverse.last_safe?.default_count ?? "—"],
    ["EQUITY LOSS", percent(reverse.last_safe?.equity_loss_pct)],
    ["TARGET", "NOT REACHED"],
  ];
  entries.forEach(([label, valueText]) => {
    const cell = document.createElement("div");
    cell.append(text("dt", label), text("dd", valueText));
    details.append(cell);
  });
  const monotonicity = reverse.non_monotonic ? ` Sampled predicate is non-monotonic; intervals: ${JSON.stringify(reverse.sampled_breach_intervals || [])}.` : "";
  $("#reverseMessage").textContent = reverse.found ? `Target triggered by ${(reverse.triggered_by || []).join(" + ")}. Threshold is the earliest grid-located bisection boundary, not a probability.${monotonicity}` : `${reverse.message || ""}${monotonicity}`;
}

function renderInstitutionRows(rows, currency) {
  const body = $("#institutionRows");
  body.replaceChildren();
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    const identity = document.createElement("td");
    identity.append(text("b", row.name), text("small", `${row.id} · ${row.kind.replaceAll("_", " ")}`));
    const stateCell = document.createElement("td");
    stateCell.append(text("span", row.status.replaceAll("_", " "), `status-pill ${row.status}`));
    tr.append(
      identity,
      stateCell,
      text("td", percent(row.capital_ratio)),
      text("td", `${number(row.liquidity_ratio, 2)}×`),
      text("td", `${compact(row.direct_asset_loss)} ${currency}`),
      text("td", compact(row.counterparty_loss)),
      text("td", compact(row.fire_sale_loss)),
      text("td", row.default_round < 0 ? "—" : `R${String(row.default_round).padStart(2, "0")}`),
    );
    body.append(tr);
  });
}

function renderActions(analysis) {
  $("#ordersEmpty").hidden = true;
  $("#ordersContent").hidden = false;
  $("#recordId").textContent = analysis.decision_record.record_id;
  const stack = $("#actionStack");
  stack.replaceChildren();
  analysis.system_action_plan.actions.forEach((action) => {
    const card = document.createElement("article");
    card.className = "action-card";
    const priority = document.createElement("div");
    priority.className = "action-priority";
    priority.append(text("span", "PRIORITY"), text("b", `P${action.priority}`));
    const main = document.createElement("div");
    main.className = "action-main";
    main.append(text("span", action.id), text("h3", action.title), text("p", action.rationale));
    const detail = document.createElement("div");
    detail.className = "action-detail";
    [["OWNER", action.owner, ""], ["TRIGGER", action.trigger, ""], ["NEXT EXECUTABLE STEP", action.next_step, ""], ["REVERSAL CONDITION", action.reversal_condition, "reversal"]].forEach(([label, value, className]) => {
      const cell = document.createElement("div");
      if (className) cell.className = className;
      cell.append(text("span", label), text("b", value));
      detail.append(cell);
    });
    card.append(priority, main, detail);
    stack.append(card);
  });
}

function providerFromFields() {
  return {
    label: state.provider.label,
    adapter: $("#providerAdapter").value,
    baseUrl: $("#providerBaseUrl").value.trim(),
    model: $("#providerModel").value.trim(),
    apiKey: $("#providerApiKey").value,
  };
}

function openProvider() {
  const provider = state.provider;
  $("#providerAdapter").value = provider.adapter;
  $("#providerBaseUrl").value = provider.baseUrl;
  $("#providerModel").value = provider.model;
  $("#providerApiKey").value = provider.apiKey;
  $$("#providerPresets button").forEach((button) => button.classList.toggle("is-selected", button.dataset.provider === state.providerName));
  resetProviderTest();
  $("#providerDialog").showModal();
}

function selectProviderPreset(event) {
  const button = event.target.closest("button[data-provider]");
  if (!button) return;
  const name = button.dataset.provider;
  const preset = PROVIDERS[name];
  if (!preset) return;
  state.providerName = name;
  state.provider = { ...preset };
  $("#providerConsent").checked = false;
  $$("#providerPresets button").forEach((item) => item.classList.toggle("is-selected", item === button));
  $("#providerAdapter").value = preset.adapter;
  $("#providerBaseUrl").value = preset.baseUrl;
  $("#providerModel").value = preset.model;
  $("#providerApiKey").value = preset.apiKey;
  resetProviderTest();
}

function resetProviderTest() {
  const panel = $("#providerTest");
  panel.classList.remove("is-ok");
  panel.querySelector("span").textContent = "NOT TESTED";
  panel.querySelector("p").textContent = "Use the offline mock or validate your key/model before generating.";
}

function toggleKey() {
  const input = $("#providerApiKey");
  input.type = input.type === "password" ? "text" : "password";
  $("#toggleKey").textContent = input.type === "password" ? "SHOW" : "HIDE";
}

async function testProvider() {
  const button = $("#testProvider");
  button.disabled = true;
  button.textContent = "TESTING CHANNEL…";
  try {
    const response = await api.testProvider(providerFromFields());
    const panel = $("#providerTest");
    panel.classList.add("is-ok");
    panel.querySelector("span").textContent = "CHANNEL READY";
    panel.querySelector("p").textContent = `${response.message} ${response.model || ""}`;
  } catch (error) {
    const panel = $("#providerTest");
    panel.classList.remove("is-ok");
    panel.querySelector("span").textContent = "TEST FAILED";
    panel.querySelector("p").textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "TEST KEY + MODEL";
  }
}

function saveProvider() {
  const provider = providerFromFields();
  if (!provider.baseUrl || !provider.model || !provider.apiKey) {
    toast("Base URL, model, and API key are required.", true);
    return;
  }
  state.provider = provider;
  const preset = PROVIDERS[state.providerName];
  provider.label = state.providerName === "custom" ? "CUSTOM / BYOK" : preset?.label || "BYOK PROVIDER";
  $("#providerLabel").textContent = provider.label;
  $("#briefProvider").textContent = provider.label;
  $("#providerDialog").close();
  toast(`Provider channel set: ${provider.label}`);
}

function setAiProgress(show, progress = 0, phase = "QUEUED") {
  $("#aiProgress").hidden = !show;
  $("#cancelAi").hidden = !show;
  $("#generateBrief").disabled = show || !state.analysis;
  $("#aiProgressBar").value = progress;
  $("#aiPercent").textContent = `${Math.round(progress)}%`;
  $("#aiPhase").textContent = phase;
}

async function refreshAiPreview(showErrors = false) {
  if (!state.analysis) return null;
  try {
    const preview = await api.aiPreview({
      taskId: state.taskId,
      analysis: state.analysis,
      qualitativeNotes: $("#qualitativeNotes").value,
    });
    state.aiPreviewFingerprint = preview.fingerprint || "";
    $("#aiEvidenceDisclosure").textContent = `${preview.disclosure || "Allowlisted payload."} Fingerprint ${state.aiPreviewFingerprint.slice(0, 12)}.`;
    $("#aiEvidencePreview").textContent = JSON.stringify(preview.evidence, null, 2);
    return preview;
  } catch (error) {
    state.aiPreviewFingerprint = "";
    $("#aiEvidencePreview").textContent = `PREVIEW ERROR: ${error.message || "unknown error"}`;
    if (showErrors) showError(error, "Could not build provider payload preview.");
    return null;
  }
}

async function generateBrief() {
  if (!state.analysis) return;
  if (!state.provider.apiKey || !state.provider.model || !state.provider.baseUrl) {
    openProvider();
    return;
  }
  const mock = state.provider.baseUrl.toLowerCase().startsWith("mock://") || state.provider.apiKey.toLowerCase() === "mock";
  if (!mock && !$("#providerConsent").checked) {
    toast("Review the payload preview and confirm provider consent first.", true);
    $("#aiEvidenceDetails").open = true;
    return;
  }
  clearInterval(state.aiPollTimer);
  $("#aiError").hidden = true;
  setAiProgress(true, 5, "QUEUEING LOCAL JOB");
  try {
    const preview = await refreshAiPreview(true);
    if (!preview) throw new Error("Provider payload preview is unavailable.");
    const job = await api.createAiJob({
      taskId: state.taskId,
      provider: state.provider,
      analysis: state.analysis,
      qualitativeNotes: $("#qualitativeNotes").value,
      consent: mock || $("#providerConsent").checked,
      evidenceFingerprint: preview.fingerprint,
    });
    state.aiJobId = job.id;
    pollAiJob();
  } catch (error) {
    setAiProgress(false);
    renderAiError(error);
  }
}

function pollAiJob() {
  clearInterval(state.aiPollTimer);
  const poll = async () => {
    if (!state.aiJobId) return;
    try {
      const job = await api.aiJob(state.aiJobId);
      setAiProgress(!["COMPLETE", "FAILED", "CANCELLED"].includes(job.state), job.progress || 0, String(job.phase || job.state).toUpperCase());
      if (job.state === "COMPLETE") {
        clearInterval(state.aiPollTimer);
        setAiProgress(false);
        renderBrief(job.result, job.usage || {});
        state.aiJobId = "";
        await refreshHistory();
        toast("System brief ready. Calculated fields remain unchanged.");
      } else if (job.state === "FAILED") {
        clearInterval(state.aiPollTimer);
        state.aiJobId = "";
        setAiProgress(false);
        renderAiError(job.error || new Error("Provider job failed."));
      } else if (job.state === "CANCELLED") {
        clearInterval(state.aiPollTimer);
        state.aiJobId = "";
        setAiProgress(false);
        toast("Provider job cancelled; any late response will be discarded.");
      }
    } catch (error) {
      clearInterval(state.aiPollTimer);
      setAiProgress(false);
      renderAiError(error);
    }
  };
  poll();
  state.aiPollTimer = setInterval(poll, 450);
}

async function cancelAiJob() {
  if (!state.aiJobId) return;
  try {
    await api.cancelAiJob(state.aiJobId);
    clearInterval(state.aiPollTimer);
    state.aiJobId = "";
    setAiProgress(false);
    toast("Cancellation recorded. Provider output will not enter the run archive.");
  } catch (error) {
    showError(error, "Could not cancel AI job.");
  }
}

function renderAiError(error) {
  const panel = $("#aiError");
  panel.hidden = false;
  panel.querySelector("p").textContent = `${error.type ? `${String(error.type).toUpperCase()}: ` : ""}${error.message || "Provider job failed."}`;
}

function renderBrief(result, usage = {}) {
  $("#briefEmpty").hidden = true;
  $("#briefContent").hidden = false;
  $("#aiError").hidden = true;
  $("#promptTokens").textContent = Number(usage.prompt_tokens || 0).toLocaleString();
  $("#completionTokens").textContent = Number(usage.completion_tokens || 0).toLocaleString();
  $("#totalTokens").textContent = Number(usage.total_tokens || 0).toLocaleString();
  const content = $("#briefContent");
  content.replaceChildren();
  const mast = document.createElement("div");
  mast.className = "brief-mast";
  mast.append(text("span", "STABILITYGRID / OPERATOR BRIEF"), text("span", result?.mock ? "OFFLINE MOCK" : String(result?.model || "BYOK MODEL")));
  content.append(mast);
  const structured = result?.structured;
  if (!structured) {
    content.append(text("h2", "Provider interpretation"));
    const pre = text("pre", result?.text || "No explanation text returned.");
    pre.className = "brief-section-block";
    content.append(pre);
    return;
  }
  content.append(text("h2", structured.headline || "System interpretation"));
  const readout = document.createElement("div");
  readout.className = "brief-readout";
  const readoutItems = Array.isArray(structured.system_readout)
    ? structured.system_readout : structured.system_readout ? [String(structured.system_readout)] : [];
  readoutItems.slice(0, 4).forEach((item, index) => {
    const cell = document.createElement("div");
    cell.append(text("span", `READOUT ${String(index + 1).padStart(2, "0")}`), text("p", item));
    readout.append(cell);
  });
  content.append(readout);
  addBriefBlock(content, "Contagion path", structured.contagion_path);
  addBriefBlock(content, "Critical nodes", structured.critical_nodes);
  addBriefBlock(content, "Reverse-stress boundary", structured.reverse_stress);
  addBriefBlock(content, "Action readout", structured.action_readout);
  if (structured.qualitative_context?.length) addBriefBlock(content, "Qualitative context", structured.qualitative_context);
  addBriefBlock(content, "Challenge questions", structured.challenge_questions);
  content.append(text("div", structured.boundary || "AI explanation does not alter deterministic outputs.", "brief-boundary"));
}

function addBriefBlock(parent, heading, value) {
  if (value == null || (Array.isArray(value) && !value.length)) return;
  const section = document.createElement("section");
  section.className = "brief-section-block";
  section.append(text("h3", heading));
  if (Array.isArray(value)) {
    const list = document.createElement("ul");
    value.forEach((item) => list.append(text("li", typeof item === "string" ? item : JSON.stringify(item))));
    section.append(list);
  } else {
    section.append(text("p", typeof value === "string" ? value : JSON.stringify(value)));
  }
  parent.append(section);
}

async function refreshHistory() {
  try {
    const response = await api.tasks();
    renderHistory(response.tasks || []);
  } catch (error) {
    showError(error, "Could not refresh run history.");
  }
}

function renderHistory(tasks) {
  $("#historyCount").textContent = String(tasks.length);
  const list = $("#historyList");
  list.replaceChildren();
  if (!tasks.length) {
    list.append(text("div", "NO LOCAL CHECKPOINTS YET. COMPLETE A SYSTEM STRESS TO CREATE THE FIRST RUN RECORD.", "archive-empty"));
    return;
  }
  tasks.forEach((task) => {
    const article = document.createElement("article");
    article.className = `history-item${task.id === state.taskId ? " is-current" : ""}`;
    const header = document.createElement("header");
    header.append(text("h3", task.name), text("span", task.state.replaceAll("_", " ")));
    const meta = document.createElement("p");
    meta.append(text("span", new Date(task.updated_at * 1000).toLocaleString()), text("span", task.fingerprint.slice(0, 10)));
    const footer = document.createElement("footer");
    const resume = text("button", "RESUME CHECKPOINT →");
    resume.type = "button";
    resume.addEventListener("click", () => resumeTask(task.id));
    const remove = text("button", "DELETE");
    remove.type = "button";
    remove.addEventListener("click", () => deleteTask(task.id));
    footer.append(resume, remove);
    article.append(header, meta, footer);
    list.append(article);
  });
}

function openHistory() {
  refreshHistory();
  $("#drawerScrim").hidden = false;
  $("#historyDrawer").classList.add("is-open");
  $("#historyDrawer").setAttribute("aria-hidden", "false");
}

function closeHistory() {
  $("#drawerScrim").hidden = true;
  $("#historyDrawer").classList.remove("is-open");
  $("#historyDrawer").setAttribute("aria-hidden", "true");
}

async function resumeTask(id) {
  try {
    const task = await api.task(id);
    const analysis = task.bundle?.analysis;
    if (!analysis) throw new Error("This checkpoint has no completed analysis to resume.");
    state.taskId = id;
    state.analysis = analysis;
    const source = task.bundle?.source_inputs;
    if (source) {
      state.source = {
        id: "resume",
        name: task.bundle.source_name || task.name,
        institutionsCsv: source.institutionsCsv || "",
        exposuresCsv: source.exposuresCsv || "",
        scenario: source.scenario || analysis.imported?.scenario,
      };
      $("#sourceTitle").textContent = state.source.name;
      $("#scenarioJson").value = JSON.stringify(state.source.scenario, null, 2);
      $("#institutionsMeta").textContent = `${csvRows(state.source.institutionsCsv)} institutions restored`;
      $("#exposuresMeta").textContent = `${csvRows(state.source.exposuresCsv)} claims restored`;
      $("#scenarioMeta").textContent = state.source.scenario?.name || "restored scenario";
      syncControls(analysis.result.scenario);
      updateSourceReady();
    }
    renderAnalysis();
    if (task.bundle.ai_explanation) renderBrief(task.bundle.ai_explanation, task.bundle.ai_usage || {});
    if (task.bundle.qualitative_notes) {
      $("#qualitativeNotes").value = task.bundle.qualitative_notes.join("\n");
      await refreshAiPreview(false);
    }
    closeHistory();
    window.location.hash = "map";
    await refreshHistory();
    toast(`Resumed checkpoint ${id.slice(0, 8)}.`);
  } catch (error) {
    showError(error, "Could not resume checkpoint.");
  }
}

async function deleteTask(id) {
  try {
    await api.deleteTask(id);
    if (state.taskId === id) state.taskId = "";
    await refreshHistory();
    toast("Checkpoint deleted.");
  } catch (error) {
    showError(error, "Could not delete checkpoint.");
  }
}

async function exportMarkdown() {
  if (!state.analysis) return;
  try {
    const payload = await api.export(state.analysis);
    downloadText(payload.filename, payload.markdown, "text/markdown;charset=utf-8");
  } catch (error) {
    showError(error, "Could not export action plan.");
  }
}

function exportRecord() {
  if (!state.analysis) return;
  const id = safeFilename(state.analysis.decision_record.record_id);
  downloadJson(`${id}-decision-record.json`, state.analysis.decision_record);
}

function exportAnalysis() {
  if (!state.analysis) return;
  const id = safeFilename(state.analysis.decision_record.record_id);
  downloadJson(`${id}-full-run.json`, state.analysis);
}

initialize();
