"use strict";

/* ------------------------------------------------------------------ state */

const DEFAULT_CREDENTIALS = {
  antminer: { username: "root", password: "toor" },
  whatsminer: { account: "admin", password: "admin" },
  avalon: { username: "admin", password: "admin" },
  innosilicon: { username: "admin", password: "admin" },
};

const VENDORS = {
  antminer: { label: "Antminer", prefix: "ant", letter: "A", noun: "Antminer" },
  whatsminer: { label: "Whatsminer", prefix: "wm", letter: "W", noun: "Whatsminer" },
  avalon: { label: "AvalonMiner", prefix: "av", letter: "V", noun: "AvalonMiner" },
  innosilicon: { label: "Innosilicon", prefix: "in", letter: "I", noun: "Innosilicon" },
};
const VENDOR_KEYS = Object.keys(VENDORS);
const vendorMeta = (vendor) => VENDORS[vendor] || { label: "Miner", prefix: "miner", letter: "M", noun: "miner" };

const state = {
  miners: new Map(),
  selected: new Set(),
  filter: "all",
  search: "",
  lastScan: null,
  cidr: "",
  detectedCidr: "",
  scanJob: null,
  activeJob: null,
  pendingApply: null,
  activity: [],
  credentials: loadStoredCredentials(),
  cidrEdited: false,
  inventoryReady: false,
  autoRefresh: true,
  monitorTimer: null,
  monitorBusy: false,
  lastMonitor: null,
  detailIp: null,
  sortKey: "ip",
  sortDir: "asc",
};

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ utils */

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function ipSortKey(ip) {
  return String(ip)
    .split(".")
    .map((part) => String(Number(part) || 0).padStart(3, "0"))
    .join(".");
}

function formatTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function formatClock(value) {
  const date = value instanceof Date ? value : new Date(value || Date.now());
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function numberOrNull(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function formatHashrate(value) {
  const rate = numberOrNull(value);
  if (rate === null || rate <= 0) return "—";
  if (rate >= 1000) return `${(rate / 1000).toFixed(2)} PH/s`;
  return `${rate.toFixed(2)} TH/s`;
}

function formatTemperature(value) {
  const temp = numberOrNull(value);
  return temp === null || temp <= 0 ? "—" : `${temp.toFixed(1)}°C`;
}

function formatPower(value) {
  const watts = numberOrNull(value);
  return watts === null || watts <= 0 ? "—" : `${Math.round(watts).toLocaleString()} W`;
}

function formatUptime(value) {
  const seconds = numberOrNull(value);
  if (seconds === null || seconds < 0) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

function healthOf(miner) {
  return miner?.health && typeof miner.health === "object" ? miner.health : {};
}

function healthLevel(miner) {
  const health = healthOf(miner);
  if (health.status === "critical") return "critical";
  if (health.status === "warn") return "warn";
  if (health.status === "ok") return "ok";
  return "unknown";
}

function healthAlerts(miner) {
  const alerts = healthOf(miner).alerts;
  return Array.isArray(alerts) ? alerts : [];
}

function slugModel(model) {
  return String(model || "miner")
    .trim()
    .toLowerCase()
    .replace(/^(antminer|whatsminer|avalonminer|avalon|innosilicon)\s+/, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "miner";
}

function renderWorker(template, record, index = 1) {
  const ip = String(record?.ip || "192.168.1.21");
  const octets = ip.split(".");
  const mapping = {
    "{ip}": ip,
    "{last}": octets.length === 4 ? octets[3] : ip,
    "{octet3}": octets.length === 4 ? octets[2] : ip,
    "{model}": slugModel(record?.model),
    "{index}": String(index),
    "{vendor}": String(record?.vendor || "miner"),
  };
  let output = String(template || "");
  for (const [token, value] of Object.entries(mapping)) {
    output = output.replaceAll(token, value);
  }
  return output;
}

const WORKER_TOKENS = ["{ip}", "{last}", "{octet3}", "{model}", "{index}", "{vendor}"];

function workerIsTemplate(value) {
  return WORKER_TOKENS.some((token) => String(value || "").includes(token));
}

function parseWorkerSpec(value, start) {
  const raw = String(value || "").trim();
  const fallback = Number.isFinite(Number(start)) ? Math.max(0, Math.trunc(Number(start))) : 1;
  if (workerIsTemplate(raw)) return { base: raw, start: fallback, template: true };
  const match = raw.match(/^(.+?)\.(\d{1,6})$/);
  if (match) return { base: match[1], start: Number(match[2]), template: false };
  return { base: raw, start: fallback, template: false };
}

function numberedWorker(base, number) {
  return `${base}.${String(number).padStart(3, "0")}`;
}

function planWorkerEntries(template, records, start) {
  const spec = parseWorkerSpec(template, start);
  return records.map((record, offset) => ({
    ip: record.ip,
    name: spec.template
      ? renderWorker(spec.base, record, spec.start + offset)
      : numberedWorker(spec.base, spec.start + offset),
  }));
}

function previewTargets(vendor) {
  const all = [...state.miners.values()]
    .filter((miner) => miner.vendor === vendor)
    .sort((a, b) => ipSortKey(a.ip).localeCompare(ipSortKey(b.ip)));
  const selected = all.filter((miner) => state.selected.has(miner.ip));
  return selected.length ? selected : all;
}

function loadStoredCredentials() {
  try {
    const raw = sessionStorage.getItem("hashdeck.credentials");
    if (!raw) return structuredClone(DEFAULT_CREDENTIALS);
    const parsed = JSON.parse(raw);
    return {
      antminer: { ...DEFAULT_CREDENTIALS.antminer, ...(parsed.antminer || {}) },
      whatsminer: { ...DEFAULT_CREDENTIALS.whatsminer, ...(parsed.whatsminer || {}) },
      avalon: { ...DEFAULT_CREDENTIALS.avalon, ...(parsed.avalon || {}) },
      innosilicon: { ...DEFAULT_CREDENTIALS.innosilicon, ...(parsed.innosilicon || {}) },
    };
  } catch {
    return structuredClone(DEFAULT_CREDENTIALS);
  }
}

function persistCredentials() {
  try {
    sessionStorage.setItem("hashdeck.credentials", JSON.stringify(state.credentials));
  } catch {
    /* session storage can be unavailable in hardened browser profiles */
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    throw new Error(payload?.error || `Request failed (HTTP ${response.status})`);
  }
  return payload;
}

/* ------------------------------------------------------------------ toasts */

function toast(message, type = "info", timeout = 5200) {
  const host = $("toasts");
  const element = document.createElement("div");
  element.className = `toast ${type}`;
  element.textContent = message;
  host.appendChild(element);
  while (host.children.length > 4) host.firstElementChild?.remove();
  window.setTimeout(() => {
    element.classList.add("out");
    window.setTimeout(() => element.remove(), 190);
  }, timeout);
}

/* --------------------------------------------------------------- activity */

function addActivity(type, text) {
  state.activity.unshift({ type, text, at: Date.now() });
  if (state.activity.length > 60) state.activity.length = 60;
  renderActivity();
}

function renderActivity() {
  const host = $("activityList");
  if (!state.activity.length) {
    host.innerHTML = '<div class="activity-empty">Nothing deployed yet. Scan a subnet to begin.</div>';
    return;
  }
  host.innerHTML = state.activity
    .map((entry) => {
      const mark = entry.type === "ok" ? "✓" : entry.type === "err" ? "!" : "i";
      return `
        <div class="activity-item">
          <span class="activity-dot ${escapeHtml(entry.type)}">${mark}</span>
          <span class="activity-text">${escapeHtml(entry.text)}</span>
          <span class="activity-time">${formatClock(entry.at)}</span>
        </div>`;
    })
    .join("");
}

/* -------------------------------------------------------- miner inventory */

function replaceMiners(records, options = {}) {
  const list = Array.isArray(records) ? records : [];
  if (options.merge) {
    for (const record of list) {
      if (record?.ip) state.miners.set(record.ip, { ...(state.miners.get(record.ip) || {}), ...record });
    }
  } else {
    state.miners = new Map(list.filter((record) => record?.ip).map((record) => [record.ip, record]));
  }
  const live = new Set(state.miners.keys());
  for (const ip of [...state.selected]) {
    if (!live.has(ip)) state.selected.delete(ip);
  }
  if (options.lastScan !== undefined) state.lastScan = options.lastScan;
  if (options.cidr !== undefined) state.cidr = options.cidr;
  state.inventoryReady = true;
  render();
}

function visibleMiners() {
  const term = state.search.trim().toLowerCase();
  const list = [...state.miners.values()]
    .filter((miner) => state.filter === "all" || miner.vendor === state.filter)
    .filter((miner) => {
      if (!term) return true;
      const poolText = (miner.pools || []).map((pool) => `${pool.url || ""} ${pool.user || ""}`).join(" ");
      return [miner.ip, miner.model, miner.hostname, miner.mac, miner.vendor, vendorMeta(miner.vendor).label, poolText]
        .join(" ")
        .toLowerCase()
        .includes(term);
    });

  const direction = state.sortDir === "desc" ? -1 : 1;
  const sortKey = state.sortKey;
  const rank = { ok: 0, warn: 1, critical: 2, unknown: 3 };
  list.sort((a, b) => {
    let result = 0;
    if (sortKey === "model") {
      result = String(a.model || "").localeCompare(String(b.model || ""), undefined, { numeric: true });
    } else if (sortKey === "hashrate") {
      result = (numberOrNull(healthOf(a).hashrate_ths) || 0) - (numberOrNull(healthOf(b).hashrate_ths) || 0);
    } else if (sortKey === "status") {
      result = (rank[healthLevel(a)] ?? 3) - (rank[healthLevel(b)] ?? 3);
    }
    if (result === 0) result = ipSortKey(a.ip).localeCompare(ipSortKey(b.ip));
    return result * direction;
  });
  return list;
}

function statusFor(miner) {
  if (!miner.online) return { kind: "err", label: "offline", detail: miner.control_error || "No response" };
  if (miner.control) return { kind: "ok", label: "ready", detail: miner.api ? miner.api.toUpperCase() : "controllable" };
  return {
    kind: "warn",
    label: "read-only",
    detail: miner.control_error || "Login or API access failed",
  };
}

function minerRow(miner) {
  const status = statusFor(miner);
  const meta = vendorMeta(miner.vendor);
  const firstPool = Array.isArray(miner.pools) ? miner.pools[0] : null;
  const selected = state.selected.has(miner.ip);
  const model = miner.model || meta.label;
  const firmware = miner.firmware || miner.hostname || "—";
  const poolUrl = firstPool?.url || "No pool configured";
  const workerText = firstPool?.user ? `worker ${firstPool.user}` : "no worker";
  const slotCount = Math.min(3, Array.isArray(miner.pools) ? miner.pools.length : 0);
  const uiUrl = `http://${miner.ip}/`;

  const health = healthOf(miner);
  const level = healthLevel(miner);
  const alerts = healthAlerts(miner);
  const hashrate = health.hashrate_ths ?? miner.hashrate_ths;
  const temp = health.max_temp_c ?? miner.temp_c;
  const fans = Array.isArray(health.fans) ? health.fans : [];
  const hasHealth = Boolean(health.source || miner.hashrate_ths || miner.temp_c || fans.length);
  const fanText = fans.length
    ? `${fans.length} fan${fans.length === 1 ? "" : "s"}`
    : "no fan data";
  const alertText = alerts.length
    ? `<span class="alert-count ${level}">${alerts.length} alert${alerts.length === 1 ? "" : "s"}</span>`
    : "";
  const healthCell = hasHealth
    ? `
        <div class="health-stack">
          <span class="health-rate">${escapeHtml(formatHashrate(hashrate))}</span>
          <span class="health-temp ${level}">${escapeHtml(formatTemperature(temp))}</span>
          <span class="health-meta">${escapeHtml(fanText)} ${alertText}</span>
        </div>`
    : '<span class="health-empty">No telemetry yet</span>';

  return `
    <tr data-ip="${escapeHtml(miner.ip)}" data-vendor="${escapeHtml(miner.vendor)}" class="${selected ? "selected" : ""}" title="Click to open the miner web page">
      <td><input class="row-check" type="checkbox" data-ip="${escapeHtml(miner.ip)}" ${selected ? "checked" : ""} aria-label="Select ${escapeHtml(miner.ip)}"></td>
      <td>
        <div class="miner-cell">
          <span class="vendor-mark vendor-${escapeHtml(miner.vendor)}">${escapeHtml(meta.letter)}</span>
          <div class="miner-id">
            <a class="miner-link" href="${escapeHtml(uiUrl)}" target="_blank" rel="noopener noreferrer" title="Open ${escapeHtml(miner.ip)} in a new tab"><strong>${escapeHtml(miner.ip)}</strong></a>
            <span title="${escapeHtml(miner.hostname || "")}">${escapeHtml(miner.hostname || `${meta.label} node`)}</span>
          </div>
        </div>
      </td>
      <td class="model-cell">
        <strong>${escapeHtml(model)}</strong>
        <span>${escapeHtml(firmware)}</span>
      </td>
      <td class="health-cell">${healthCell}</td>
      <td class="pool-cell">
        <code title="${escapeHtml(poolUrl)}">${escapeHtml(poolUrl)}</code>
        <span>${escapeHtml(workerText)} · ${slotCount}/3 slots</span>
      </td>
      <td>
        <div class="status-wrap">
          <span class="badge ${status.kind}">${escapeHtml(status.label)}</span>
          <small title="${escapeHtml(status.detail)}">${escapeHtml(status.detail)}</small>
        </div>
      </td>
      <td>
        <div class="row-actions">
          <button class="row-btn" type="button" data-action="details" data-ip="${escapeHtml(miner.ip)}" title="Open telemetry for ${escapeHtml(miner.ip)}" aria-label="Open telemetry for ${escapeHtml(miner.ip)}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 19V9"/><path d="M10 19V5"/><path d="M16 19v-7"/><path d="M22 19H2"/></svg>
          </button>
          <a class="row-btn" href="${escapeHtml(uiUrl)}" target="_blank" rel="noopener noreferrer" title="Open ${escapeHtml(miner.ip)} web page" aria-label="Open ${escapeHtml(miner.ip)} web page">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 4h6v6"/><path d="M20 4 11 13"/><path d="M20 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h5"/></svg>
          </a>
          <button class="row-btn" type="button" data-action="refresh" data-ip="${escapeHtml(miner.ip)}" title="Refresh this miner" aria-label="Refresh ${escapeHtml(miner.ip)}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/></svg>
          </button>
        </div>
      </td>
    </tr>`;
}

function render() {
  const all = [...state.miners.values()];
  const groups = Object.fromEntries(VENDOR_KEYS.map((key) => [key, all.filter((miner) => miner.vendor === key)]));
  const selectedMiners = all.filter((miner) => state.selected.has(miner.ip));
  const selectedGroups = Object.fromEntries(
    VENDOR_KEYS.map((key) => [key, selectedMiners.filter((miner) => miner.vendor === key)]),
  );
  const visible = visibleMiners();
  const other = groups.avalon.length + groups.innosilicon.length;

  $("statTotal").textContent = String(all.length);
  $("statAnt").textContent = String(groups.antminer.length);
  $("statWm").textContent = String(groups.whatsminer.length);
  $("statOther").textContent = String(other);
  $("statSelected").textContent = String(selectedMiners.length);
  const pct = (count, total) => (total ? `${Math.round((count / total) * 100)}%` : "0%");
  document.querySelector(".stat-total .stat-bar i").style.width = pct(all.length, Math.max(all.length, 1));
  document.querySelector(".stat-ant .stat-bar i").style.width = pct(groups.antminer.length, Math.max(all.length, 1));
  document.querySelector(".stat-wm .stat-bar i").style.width = pct(groups.whatsminer.length, Math.max(all.length, 1));
  document.querySelector(".stat-other .stat-bar i").style.width = pct(other, Math.max(all.length, 1));
  document.querySelector(".stat-selected .stat-bar i").style.width = pct(selectedMiners.length, Math.max(all.length, 1));

  $("statTotalSub").textContent = state.lastScan ? `scanned ${formatTime(state.lastScan)}` : "waiting for scan";
  $("statAntSub").textContent = groups.antminer.length ? `${selectedGroups.antminer.length} selected` : "HTTP CGI control";
  $("statWmSub").textContent = groups.whatsminer.length ? `${selectedGroups.whatsminer.length} selected` : "API v2 / v3 control";
  $("statOtherSub").textContent = other ? `${groups.avalon.length} Avalon · ${groups.innosilicon.length} Inno` : "CGMiner / REST control";
  $("statSelectedSub").textContent = selectedMiners.length
    ? `${VENDOR_KEYS.map((key) => selectedGroups[key].length).filter(Boolean).join(" · ")}`
    : "ready to deploy";

  $("fleetCount").textContent = String(all.length);
  $("cntAll").textContent = String(all.length);
  $("cntAnt").textContent = String(groups.antminer.length);
  $("cntWm").textContent = String(groups.whatsminer.length);
  $("cntAv").textContent = String(groups.avalon.length);
  $("cntIn").textContent = String(groups.innosilicon.length);

  $("fleetBody").innerHTML = visible.map(minerRow).join("");
  $("emptyState").hidden = all.length > 0;
  $("emptyFilter").hidden = !(all.length > 0 && visible.length === 0);

  const allVisibleSelected = visible.length > 0 && visible.every((miner) => state.selected.has(miner.ip));
  const someVisibleSelected = visible.some((miner) => state.selected.has(miner.ip));
  $("checkAll").checked = allVisibleSelected;
  $("checkAll").indeterminate = !allVisibleSelected && someVisibleSelected;
  $("btnSelectAll").textContent = allVisibleSelected ? "Clear visible" : "Select all";

  for (const key of VENDOR_KEYS) {
    const meta = VENDORS[key];
    setTargetChip(`${meta.prefix}TargetChip`, selectedGroups[key].length);
    $(`${meta.prefix}SelectedCount`).textContent = `(${selectedGroups[key].length})`;
    $(`${meta.prefix}AllCount`).textContent = `(${groups[key].length})`;
    $(`btnApply${meta.prefix[0].toUpperCase()}${meta.prefix.slice(1)}Selected`).disabled = selectedGroups[key].length === 0;
    $(`btnApply${meta.prefix[0].toUpperCase()}${meta.prefix.slice(1)}All`).disabled = groups[key].length === 0;
  }

  for (const header of document.querySelectorAll("th.sortable")) {
    header.classList.toggle("sorted", header.dataset.sort === state.sortKey);
    header.dataset.dir = header.dataset.sort === state.sortKey ? state.sortDir : "";
  }

  updatePreviews();
  updateMonitorStamp();
  if (state.detailIp) {
    const miner = state.miners.get(state.detailIp);
    if (miner) renderMinerDetail(miner);
  }
}

function setTargetChip(id, count) {
  const element = $(id);
  element.textContent = `${count} selected`;
  element.classList.toggle("armed", count > 0);
}

/* --------------------------------------------------------------- previews */

function updatePreview(vendor) {
  const meta = vendorMeta(vendor);
  const prefix = meta.prefix;
  const template = $(`${prefix}Worker`).value.trim();
  const rawStart = $(`${prefix}WorkerStart`).value;
  const start = rawStart === "" ? 1 : rawStart;
  const preview = $(`${prefix}Preview`);
  if (!template) {
    preview.textContent = "saeed.001";
    preview.title = "Enter a base name such as saeed";
    return;
  }
  let targets = previewTargets(vendor);
  if (!targets.length) {
    targets = [{ ip: "192.168.1.21", model: vendor, vendor }];
  }
  const entries = planWorkerEntries(template, targets, start);
  const first = entries[0].name;
  const last = entries[entries.length - 1].name;
  preview.textContent = entries.length > 1 ? `${first} → ${last}` : first;
  preview.title = entries.map((entry) => `${entry.ip} → ${entry.name}`).join("\n");
}

function updatePreviews() {
  for (const key of VENDOR_KEYS) updatePreview(key);
}

/* ------------------------------------------------------------------ network */

async function loadNetwork() {
  try {
    const data = await api("/api/network");
    const interfaces = data.interfaces || [];
    const primary = interfaces.find((item) => item.cidr === data.recommended_cidr) || interfaces[0];
    if (primary) {
      $("netPillText").textContent = `${primary.name} · ${primary.ip}/${primary.prefix}`;
      $("btnUseDetected").textContent = `${primary.name} · ${primary.ip}/${primary.prefix}`;
      $("btnUseDetected").dataset.cidr = primary.cidr;
    }
    if (!state.cidrEdited && data.recommended_cidr) {
      $("cidrInput").value = data.recommended_cidr;
    }
    state.detectedCidr = data.recommended_cidr || "";
    state.cidr = data.recommended_cidr || state.cidr;
    const maxHosts = data.max_hosts || 4096;
    $("consoleFoot").textContent = `TCP discovery across ports 80, 4028, 4433 and 8443 · up to ${maxHosts.toLocaleString()} addresses per sweep.`;
  } catch (error) {
    $("netPillText").textContent = "network unavailable";
    $("consoleFoot").textContent = "Could not read local interfaces. Enter a subnet manually.";
    toast(error.message, "warn");
  }
}

/* --------------------------------------------------------------------- scan */

function setConsoleStatus(mode, label) {
  const element = $("consoleStatus");
  element.className = `console-status ${mode}`;
  element.innerHTML = `<i></i> ${escapeHtml(label)}`;
}

function setScanControls(running) {
  $("btnScan").disabled = running;
  $("btnEmptyScan").disabled = running;
  $("btnScan").querySelector("span").textContent = running ? "Scanning…" : "Scan network";
}

async function startScan() {
  if (state.scanJob) return;
  await loadNetwork();
  const cidr = $("cidrInput").value.trim();
  if (!cidr) {
    toast("Enter a subnet, for example 192.168.1.0/24.", "warn");
    $("cidrInput").focus();
    return;
  }

  state.selected.clear();
  state.scanJob = "pending";
  setScanControls(true);
  setConsoleStatus("active", "sweeping");
  $("scanProgress").hidden = false;
  $("scanProgressText").textContent = "Probing addresses…";
  $("scanProgressCount").textContent = "0 / 0";
  $("scanProgressFill").style.width = "0%";
  $("scanFound").textContent = "0";
  render();

  try {
    const response = await api("/api/scan", {
      method: "POST",
      body: JSON.stringify({ cidr, credentials: state.credentials }),
    });
    state.scanJob = response.job_id;
    pollScan(response.job_id);
  } catch (error) {
    state.scanJob = null;
    setScanControls(false);
    setConsoleStatus("", "idle");
    toast(error.message, "err");
  }
}

async function pollScan(jobId) {
  let failures = 0;
  const tick = async () => {
    try {
      const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
      failures = 0;
      const total = job.total || 0;
      const done = job.done || 0;
      $("scanProgressCount").textContent = `${done} / ${total || "?"}`;
      $("scanProgressFill").style.width = `${Math.min(100, job.progress || 0)}%`;
      $("scanFound").textContent = String(job.found ?? 0);
      $("scanProgressText").textContent =
        job.status === "running" ? "Probing addresses…" : "Sweep complete";

      if (job.status === "running") {
        if (total && done > 0) {
          $("consoleFoot").textContent = `Scanning ${done} of ${total} addresses · ${job.found || 0} miners found.`;
        }
        window.setTimeout(tick, 650);
        return;
      }

      state.scanJob = null;
      setScanControls(false);

      if (job.status === "error") {
        setConsoleStatus("", "failed");
        $("scanProgressText").textContent = job.error || "Scan failed";
        toast(job.error || "Scan failed.", "err");
        return;
      }

      setConsoleStatus("done", "complete");
      $("scanProgressText").textContent = `Sweep complete · ${job.found || 0} miners found`;
      $("scanProgressFill").style.width = "100%";
      replaceMiners(job.miners || [], {
        lastScan: Date.now(),
        cidr: $("cidrInput").value.trim(),
      });
      addActivity(
        "info",
        `Scanned ${$("cidrInput").value.trim()} and found ${job.found || 0} miner${job.found === 1 ? "" : "s"}.`,
      );
      const scannedCidr = $("cidrInput").value.trim();
      if ((job.found || 0) === 0 && state.detectedCidr && scannedCidr !== state.detectedCidr) {
        setConsoleStatus("", "check subnet");
        toast(
          `No miners answered on ${scannedCidr}. This machine is on ${state.detectedCidr} — scan that subnet instead.`,
          "warn",
          10000,
        );
      } else if ((job.found || 0) === 0) {
        toast(
          "No miners answered. Check that they are on this subnet and that Wi-Fi client isolation is off.",
          "warn",
          9000,
        );
      } else {
        toast(`Scan complete — ${job.found} miner${job.found === 1 ? "" : "s"} found.`, "ok");
      }
    } catch (error) {
      failures += 1;
      if (failures >= 4) {
        state.scanJob = null;
        setScanControls(false);
        setConsoleStatus("", "disconnected");
        toast(`Lost contact with the scanner: ${error.message}`, "err");
        return;
      }
      window.setTimeout(tick, 1200);
    }
  };
  tick();
}

async function loadMiners() {
  try {
    const data = await api("/api/miners");
    replaceMiners(data.miners || [], {
      lastScan: data.last_scan,
      cidr: data.cidr,
    });
  } catch (error) {
    toast(`Could not load miner inventory: ${error.message}`, "err");
  }
}

/* --------------------------------------------------------------- selections */

function toggleMiner(ip, checked) {
  if (checked) state.selected.add(ip);
  else state.selected.delete(ip);
  render();
}

/* --------------------------------------------------------------- job dialog */

function resetJobDialog() {
  $("jobResults").innerHTML = "";
  $("jobProgressFill").style.width = "0%";
  $("jobCount").textContent = "0 / 0";
  $("jobPhase").textContent = "Starting…";
  $("btnJobClose").disabled = true;
  $("btnJobDone").disabled = true;
  $("btnJobDone").textContent = "Close";
}

function openJobDialog(title, subtitle, eyebrow = "DEPLOYMENT") {
  resetJobDialog();
  $("jobEyebrow").textContent = eyebrow;
  $("jobTitle").textContent = title;
  $("jobSub").textContent = subtitle;
  if (!$("jobDialog").open) $("jobDialog").showModal();
}

function resultRow(result) {
  const ok = Boolean(result.ok);
  const message = result.message || (ok ? "Updated" : "Failed");
  const worker = result.worker ? ` · ${result.worker}` : "";
  return `
    <div class="job-result ${ok ? "ok" : "err"}">
      <span class="dot"></span>
      <strong>${escapeHtml(result.ip || "miner")}</strong>
      <span title="${escapeHtml(message)}">${escapeHtml(message)}${escapeHtml(worker)}</span>
    </div>`;
}

function renderJobResults(results) {
  if (!Array.isArray(results) || !results.length) return;
  $("jobResults").innerHTML = results.map(resultRow).join("");
  const host = $("jobResults");
  host.scrollTop = host.scrollHeight;
}

async function followJob(jobId, options = {}) {
  state.activeJob = jobId;
  let failures = 0;
  const finishedLabel = options.finishedLabel || "Complete";

  const tick = async () => {
    try {
      const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
      failures = 0;
      const total = job.total || 0;
      const done = job.done || 0;
      $("jobCount").textContent = `${done} / ${total || "?"}`;
      $("jobProgressFill").style.width = `${Math.min(100, job.progress || 0)}%`;
      $("jobPhase").textContent =
        job.status === "running" ? options.runningLabel || "Working…" : job.status === "error" ? "Failed" : finishedLabel;
      renderJobResults(job.results);

      if (job.miners) replaceMiners(job.miners, { merge: true });

      if (job.status === "running") {
        window.setTimeout(tick, 600);
        return;
      }

      state.activeJob = null;
      $("btnJobClose").disabled = false;
      $("btnJobDone").disabled = false;

      if (job.status === "error") {
        $("jobResults").innerHTML = `<div class="job-result err"><span class="dot"></span><strong>job</strong><span>${escapeHtml(job.error || "Job failed")}</span></div>`;
        $("jobProgressFill").style.width = "100%";
        toast(job.error || "The job failed.", "err");
        return;
      }

      $("jobProgressFill").style.width = "100%";
      renderJobResults(job.results);
      options.onComplete?.(job);
    } catch (error) {
      failures += 1;
      if (failures >= 4) {
        state.activeJob = null;
        $("btnJobClose").disabled = false;
        $("btnJobDone").disabled = false;
        $("jobPhase").textContent = "Connection lost";
        toast(`Lost contact with the server: ${error.message}`, "err");
        return;
      }
      window.setTimeout(tick, 1400);
    }
  };
  tick();
}

/* --------------------------------------------------------------- refreshing */

async function refreshIps(ips, label = "Refresh fleet") {
  const unique = [...new Set(ips)].filter((ip) => state.miners.has(ip));
  if (!unique.length) {
    toast("Select at least one miner to refresh.", "warn");
    return;
  }
  if (state.activeJob || state.scanJob) {
    toast("Wait for the current operation to finish.", "warn");
    return;
  }
  openJobDialog(label, `Re-reading status, pools and credentials for ${unique.length} miner${unique.length === 1 ? "" : "s"}.`, "REFRESH");
  $("jobPhase").textContent = "Connecting…";
  $("jobCount").textContent = `0 / ${unique.length}`;
  try {
    const response = await api("/api/refresh", {
      method: "POST",
      body: JSON.stringify({ ips: unique, credentials: state.credentials }),
    });
    followJob(response.job_id, {
      runningLabel: "Reading miners…",
      finishedLabel: "Refresh complete",
      onComplete: (job) => {
        const failed = (job.results || []).filter((result) => !result.ok).length;
        const ok = (job.results || []).length - failed;
        toast(`Refreshed ${ok} miner${ok === 1 ? "" : "s"}${failed ? ` · ${failed} failed` : ""}.`, failed ? "warn" : "ok");
        addActivity("info", `Refreshed ${ok} miner${ok === 1 ? "" : "s"}${failed ? `; ${failed} did not respond` : ""}.`);
      },
    });
  } catch (error) {
    $("btnJobClose").disabled = false;
    $("btnJobDone").disabled = false;
    $("jobPhase").textContent = "Failed";
    toast(error.message, "err");
  }
}

async function refreshSelected() {
  if (!state.selected.size) {
    toast("Select miners first, or use the refresh icon on a row.", "warn");
    return;
  }
  await refreshIps([...state.selected]);
}

/* --------------------------------------------------------- live telemetry */

function updateMonitorStamp() {
  const stamp = $("monitorStamp");
  if (!stamp) return;
  if (!state.autoRefresh) {
    stamp.textContent = "Live telemetry paused";
    stamp.classList.remove("live");
    $("btnLive").classList.remove("on");
    $("btnLive").setAttribute("aria-pressed", "false");
    $("btnLive").querySelector("span").textContent = "Live off";
    return;
  }
  $("btnLive").classList.add("on");
  $("btnLive").setAttribute("aria-pressed", "true");
  $("btnLive").querySelector("span").textContent = "Live · 30s";
  stamp.classList.add("live");
  stamp.textContent = state.lastMonitor
    ? `Telemetry updated ${formatClock(state.lastMonitor)}`
    : "Live telemetry armed";
}

function scheduleMonitor(delay = 30000) {
  window.clearTimeout(state.monitorTimer);
  if (!state.autoRefresh) return;
  state.monitorTimer = window.setTimeout(() => runMonitor(), delay);
}

async function runMonitor({ manual = false } = {}) {
  if (!state.autoRefresh && !manual) return;
  if (state.monitorBusy || state.scanJob || state.activeJob) {
    scheduleMonitor();
    return;
  }
  const ips = [...state.miners.values()]
    .filter((miner) => miner.online !== false)
    .map((miner) => miner.ip);
  if (!ips.length) {
    scheduleMonitor();
    return;
  }
  state.monitorBusy = true;
  try {
    const data = await api("/api/monitor", {
      method: "POST",
      body: JSON.stringify({ ips, credentials: state.credentials }),
    });
    if (Array.isArray(data.miners) && data.miners.length) {
      replaceMiners(data.miners, { merge: true });
    }
    state.lastMonitor = Date.now();
    updateMonitorStamp();
    if (manual) {
      const failed = Array.isArray(data.errors) ? data.errors.length : 0;
      toast(
        failed
          ? `Telemetry updated · ${failed} miner${failed === 1 ? "" : "s"} did not answer.`
          : "Telemetry updated for every online miner.",
        failed ? "warn" : "ok",
      );
    }
  } catch (error) {
    if (manual) toast(`Telemetry refresh failed: ${error.message}`, "err");
  } finally {
    state.monitorBusy = false;
    scheduleMonitor();
  }
}

function toggleAutoRefresh() {
  state.autoRefresh = !state.autoRefresh;
  updateMonitorStamp();
  if (state.autoRefresh) {
    toast("Live telemetry on — refreshing every 30 seconds.", "info");
    scheduleMonitor(1500);
  } else {
    window.clearTimeout(state.monitorTimer);
    toast("Live telemetry paused. Rows keep their last reading.", "info");
  }
}

/* -------------------------------------------------------- miner telemetry */

function metricTile(label, value, sub = "") {
  return `
    <div class="md-metric">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
      ${sub ? `<small>${escapeHtml(sub)}</small>` : ""}
    </div>`;
}

function renderMinerDetail(miner) {
  const meta = vendorMeta(miner.vendor);
  const health = healthOf(miner);
  const level = healthLevel(miner);
  const alerts = healthAlerts(miner);
  const boards = Array.isArray(health.boards) ? health.boards : [];
  const fans = Array.isArray(health.fans) ? health.fans : [];
  const pools = Array.isArray(miner.pools) ? miner.pools : [];

  $("mdVendor").textContent = `${meta.label.toUpperCase()} · TELEMETRY`;
  $("mdTitle").textContent = miner.ip;
  $("mdSub").textContent = [miner.model, miner.firmware, miner.hostname].filter(Boolean).join(" · ") || meta.label;
  $("mdBadges").innerHTML = `
    <span class="badge ${miner.online === false ? "err" : miner.control ? "ok" : "warn"}">${miner.online === false ? "offline" : miner.control ? "controllable" : "read-only"}</span>
    <span class="badge health-${level}">${level === "unknown" ? "no telemetry" : level}</span>
    ${miner.health_error ? `<span class="md-health-error">${escapeHtml(miner.health_error)}</span>` : ""}`;

  const rate = health.hashrate_ths ?? miner.hashrate_ths;
  const temp = health.max_temp_c ?? miner.temp_c;
  const avgTemp = health.avg_temp_c;
  const fanText = fans.length
    ? fans.map((fan) => (fan.rpm ? `${fan.rpm} rpm` : fan.percent != null ? `${fan.percent}%` : "—")).join(" · ")
    : "—";
  $("mdMetrics").innerHTML = [
    metricTile("Hashrate", formatHashrate(rate), health.source ? `source ${health.source}` : ""),
    metricTile("Max temp", formatTemperature(temp), avgTemp ? `avg ${formatTemperature(avgTemp)}` : ""),
    metricTile("Power", formatPower(health.power_w), health.efficiency_j_th ? `${health.efficiency_j_th} J/TH` : ""),
    metricTile("Uptime", formatUptime(health.uptime_s), miner.last_health_at ? `read ${formatTime(miner.last_health_at * 1000)}` : ""),
    metricTile("Fans", String(fans.length || "—"), fanText),
    metricTile("Boards", String(boards.length || "—"), `${pools.length}/3 pool slots`),
  ].join("");

  $("mdAlerts").innerHTML = alerts.length
    ? alerts
        .map(
          (alert) =>
            `<div class="md-alert ${escapeHtml(alert.level || "warn")}"><span>${escapeHtml(alert.message || "")}</span></div>`,
        )
        .join("")
    : '<div class="md-alert ok"><span>All clear — temperatures, fans and hash boards look healthy.</span></div>';

  $("mdBoards").innerHTML = boards.length
    ? boards
        .map((board) => {
          const name = `Board ${Number(board.index ?? 0) + 1}`;
          const chip = board.chip_temp_c ?? board.temp_c;
          return `
            <div class="md-row">
              <div><strong>${escapeHtml(name)}</strong><span>${board.chips != null ? `${board.chips} chips` : "chip count n/a"}</span></div>
              <div class="md-row-values">
                <span class="${chip != null && chip >= 90 ? "hot" : chip != null && chip >= 80 ? "warm" : ""}">${escapeHtml(formatTemperature(chip))}</span>
                <span>${escapeHtml(formatHashrate(board.hashrate_ths))}</span>
                <span>${board.hw_errors != null ? `${board.hw_errors} HW err` : ""}</span>
              </div>
            </div>`;
        })
        .join("")
    : '<div class="md-empty">This miner did not report per-board data.</div>';

  $("mdFans").innerHTML = `
    <div class="md-row"><div><strong>Fans</strong><span>${escapeHtml(fanText)}</span></div></div>
    <div class="md-row"><div><strong>Power</strong><span>${escapeHtml(formatPower(health.power_w))}</span></div></div>
    <div class="md-row"><div><strong>Uptime</strong><span>${escapeHtml(formatUptime(health.uptime_s))}</span></div></div>
    <div class="md-row"><div><strong>Efficiency</strong><span>${health.efficiency_j_th ? `${health.efficiency_j_th} J/TH` : "—"}</span></div></div>`;

  $("mdPools").innerHTML = pools.length
    ? pools
        .slice(0, 3)
        .map(
          (pool, index) => `
            <div class="md-row">
              <div><strong>Slot ${index + 1}</strong><span>${escapeHtml(pool.status || "configured")}</span></div>
              <div class="md-pool"><code>${escapeHtml(pool.url || "empty")}</code><span>${escapeHtml(pool.user || "no worker")}</span></div>
            </div>`,
        )
        .join("")
    : '<div class="md-empty">No pools reported.</div>';

  $("btnMinerOpen").dataset.ip = miner.ip;
}

function openMinerDetail(ip) {
  const miner = state.miners.get(ip);
  if (!miner) return;
  state.detailIp = ip;
  renderMinerDetail(miner);
  if (!$("minerDialog").open) $("minerDialog").showModal();
}

async function refreshDetail() {
  const ip = state.detailIp;
  if (!ip) return;
  $("btnMinerRefresh").disabled = true;
  try {
    const data = await api("/api/monitor", {
      method: "POST",
      body: JSON.stringify({ ips: [ip], credentials: state.credentials }),
    });
    if (Array.isArray(data.miners) && data.miners.length) {
      replaceMiners(data.miners, { merge: true });
    }
    state.lastMonitor = Date.now();
    updateMonitorStamp();
    const miner = state.miners.get(ip);
    if (miner) renderMinerDetail(miner);
    const error = (data.errors || [])[0];
    toast(error ? `${ip}: ${error.message}` : `Telemetry refreshed for ${ip}.`, error ? "warn" : "ok");
  } catch (error) {
    toast(`Telemetry refresh failed: ${error.message}`, "err");
  } finally {
    $("btnMinerRefresh").disabled = false;
  }
}

function openMinerUi(ip) {
  const opened = window.open(`http://${ip}/`, "_blank", "noopener,noreferrer");
  if (!opened) {
    toast("Your browser blocked the new tab. Allow pop-ups for this page to open miner pages.", "warn");
  }
}

/* ------------------------------------------------------------------- deploy */

function profileFor(vendor) {
  const prefix = vendorMeta(vendor).prefix;
  const rawStart = $(`${prefix}WorkerStart`).value;
  return {
    pool_url: $(`${prefix}PoolUrl`).value.trim(),
    worker: $(`${prefix}Worker`).value.trim(),
    worker_start: rawStart === "" ? 1 : Number(rawStart),
    pool_password: $(`${prefix}PoolPass`).value,
  };
}

function validateProfile(profile) {
  if (!profile.pool_url) return "Enter the pool URL.";
  if (!profile.worker) return "Enter a worker base name or template.";
  if (profile.worker.includes("/") || /\s/.test(profile.worker)) return "Worker names cannot contain spaces or '/'.";
  if (!profile.pool_url.includes(":")) return "Pool URL must include a port, for example pool.example.com:3333.";
  if (!Number.isInteger(profile.worker_start) || profile.worker_start < 0 || profile.worker_start > 999999) {
    return "Start number must be a whole number between 0 and 999,999.";
  }
  return "";
}

function selectedIpsFor(vendor) {
  return [...state.selected].filter((ip) => state.miners.get(ip)?.vendor === vendor);
}

function allIpsFor(vendor) {
  return [...state.miners.values()].filter((miner) => miner.vendor === vendor).map((miner) => miner.ip);
}

function orderedRecords(ips) {
  return ips
    .map((ip) => state.miners.get(ip))
    .filter(Boolean)
    .sort((a, b) => ipSortKey(a.ip).localeCompare(ipSortKey(b.ip)));
}

function requestApply(vendor, scope) {
  const ips = scope === "all" ? allIpsFor(vendor) : selectedIpsFor(vendor);
  const name = vendorMeta(vendor).noun;
  if (!ips.length) {
    toast(`No ${name} miners in this target set.`, "warn");
    return;
  }
  const profile = profileFor(vendor);
  const problem = validateProfile(profile);
  if (problem) {
    toast(problem, "warn");
    return;
  }

  const records = orderedRecords(ips);
  const entries = planWorkerEntries(profile.worker, records, profile.worker_start);
  const seen = new Set();
  for (const entry of entries) {
    if (seen.has(entry.name)) {
      toast(`Worker name "${entry.name}" would be used twice. Use a base name or a unique token.`, "warn", 7000);
      return;
    }
    seen.add(entry.name);
  }

  state.pendingApply = { vendor, ips: records.map((record) => record.ip), profile, entries };
  $("confirmTitle").textContent = `Update ${entries.length} ${name}${entries.length === 1 ? "" : "s"}?`;
  const rebootNote = vendor === "avalon" ? " The miner reboots after the pools are saved." : "";
  $("confirmSub").textContent = `All 3 pool slots on each miner will receive that miner's worker name and the same pool URL. Mining may pause briefly.${rebootNote}`;
  const mapping = entries
    .slice(0, 4)
    .map((entry) => `${entry.ip} → ${entry.name}`)
    .join(" · ");
  const rows = [
    ["Vendor", name],
    ["Targets", entries.slice(0, 4).map((entry) => entry.ip).join(", ") + (entries.length > 4 ? ` +${entries.length - 4} more` : "")],
    ["Pool", profile.pool_url],
    ["Slots", "All 3 slots · identical URL, worker and password"],
    ["Workers", entries.length > 1 ? `${entries[0].name} → ${entries[entries.length - 1].name}` : entries[0].name],
    ["Mapping", mapping + (entries.length > 4 ? ` · +${entries.length - 4} more` : "")],
    ["Pool password", profile.pool_password || "(empty)"],
  ];
  $("confirmSummary").innerHTML = rows
    .map(
      ([label, value]) =>
        `<div class="confirm-line"><span>${escapeHtml(label)}</span><strong title="${escapeHtml(value)}">${escapeHtml(value)}</strong></div>`,
    )
    .join("");
  $("confirmDialog").showModal();
}

async function deployPending() {
  const pending = state.pendingApply;
  if (!pending) return;
  const { vendor, ips, profile } = pending;
  $("confirmDialog").close();
  state.pendingApply = null;

  const name = vendorMeta(vendor).noun;
  openJobDialog(
    `Updating ${ips.length} ${name}${ips.length === 1 ? "" : "s"}…`,
    "Writing all 3 pool slots and worker names in parallel. Leave this window open until every miner reports back.",
    "BULK DEPLOY",
  );
  $("jobPhase").textContent = "Connecting…";
  $("jobCount").textContent = `0 / ${ips.length}`;

  try {
    const response = await api("/api/apply", {
      method: "POST",
      body: JSON.stringify({
        vendor,
        ips,
        pool_url: profile.pool_url,
        worker: profile.worker,
        worker_start: profile.worker_start,
        pool_password: profile.pool_password,
        credentials: state.credentials,
      }),
    });
    followJob(response.job_id, {
      runningLabel: "Writing configuration…",
      finishedLabel: "Deployment complete",
      onComplete: (job) => {
        const results = job.results || [];
        const failed = results.filter((result) => !result.ok);
        const ok = results.length - failed.length;
        for (const result of results) {
          addActivity(
            result.ok ? "ok" : "err",
            `${result.ip} · ${result.message || (result.ok ? "Configuration accepted" : "Update failed")}`,
          );
        }
        addActivity(
          "info",
          `${name} deployment finished: ${ok} updated${failed.length ? `, ${failed.length} failed` : ""}.`,
        );
        toast(
          failed.length
            ? `${ok} updated · ${failed.length} failed. Check the result list.`
            : `${ok} ${name}${ok === 1 ? "" : "s"} updated successfully.`,
          failed.length ? "warn" : "ok",
          7000,
        );
      },
    });
  } catch (error) {
    $("btnJobClose").disabled = false;
    $("btnJobDone").disabled = false;
    $("jobPhase").textContent = "Failed";
    $("jobResults").innerHTML = `<div class="job-result err"><span class="dot"></span><strong>request</strong><span>${escapeHtml(error.message)}</span></div>`;
    toast(error.message, "err");
  }
}

/* ------------------------------------------------------------------- export */

async function exportSnapshot() {
  try {
    const data = await api("/api/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    link.href = url;
    link.download = `hashdeck-${stamp}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    toast("Fleet snapshot exported.", "ok");
  } catch (error) {
    toast(`Export failed: ${error.message}`, "err");
  }
}

/* ----------------------------------------------------------------- settings */

function credsToInputs() {
  $("credAntUser").value = state.credentials.antminer.username;
  $("credAntPass").value = state.credentials.antminer.password;
  $("credWmUser").value = state.credentials.whatsminer.account;
  $("credWmPass").value = state.credentials.whatsminer.password;
  $("credAvUser").value = state.credentials.avalon.username;
  $("credAvPass").value = state.credentials.avalon.password;
  $("credInUser").value = state.credentials.innosilicon.username;
  $("credInPass").value = state.credentials.innosilicon.password;
}

function saveCredentials() {
  state.credentials = {
    antminer: {
      username: $("credAntUser").value.trim() || "root",
      password: $("credAntPass").value,
    },
    whatsminer: {
      account: $("credWmUser").value.trim() || "admin",
      password: $("credWmPass").value,
    },
    avalon: {
      username: $("credAvUser").value.trim() || "admin",
      password: $("credAvPass").value,
    },
    innosilicon: {
      username: $("credInUser").value.trim() || "admin",
      password: $("credInPass").value,
    },
  };
  persistCredentials();
  $("settingsDialog").close();
  toast("Credentials saved for this browser session.", "ok");
}

function resetCredentials() {
  state.credentials = structuredClone(DEFAULT_CREDENTIALS);
  credsToInputs();
  persistCredentials();
  toast("Defaults restored. Save to confirm.", "info");
}

async function quitApp() {
  const ok = window.confirm(
    "Quit HashDeck?\n\nThe dashboard will stop. Your miners keep hashing with their current settings."
  );
  if (!ok) return;
  const btn = $("btnQuit");
  btn.disabled = true;
  btn.textContent = "Stopping…";
  try {
    await fetch("/api/quit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
  } catch (_) {
    /* The server closes the socket while shutting down, so this is normal. */
  }
  document.body.innerHTML = `
    <main class="quit-screen">
      <div class="quit-card">
        <p class="micro-label">HASHDECK</p>
        <h1>Dashboard stopped</h1>
        <p>You can close this tab. Your miners keep mining with their current pool settings.</p>
        <p class="quit-hint">Start HashDeck again from your desktop shortcut or application menu.</p>
      </div>
    </main>`;
  document.title = "HashDeck stopped";
}

/* ----------------------------------------------------------------- bindings */

function bindEvents() {
  $("btnScan").addEventListener("click", startScan);
  $("btnEmptyScan").addEventListener("click", startScan);
  $("cidrInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") startScan();
  });
  $("cidrInput").addEventListener("input", () => {
    state.cidrEdited = true;
  });
  $("btnUseDetected").addEventListener("click", () => {
    const cidr = $("btnUseDetected").dataset.cidr;
    if (cidr) {
      $("cidrInput").value = cidr;
      state.cidrEdited = false;
      $("cidrInput").focus();
    }
  });

  $("btnRefresh").addEventListener("click", refreshSelected);
  $("btnExport").addEventListener("click", exportSnapshot);
  $("btnSettings").addEventListener("click", () => {
    credsToInputs();
    $("settingsDialog").showModal();
  });
  $("btnSaveCreds").addEventListener("click", saveCredentials);
  $("btnResetCreds").addEventListener("click", resetCredentials);
  $("btnQuit").addEventListener("click", quitApp);
  $("btnSettingsClose").addEventListener("click", () => $("settingsDialog").close());
  $("btnSettingsCancel").addEventListener("click", () => $("settingsDialog").close());

  for (const vendor of VENDOR_KEYS) {
    const { prefix } = vendorMeta(vendor);
    const workerId = `${prefix}Worker`;
    const startId = `${prefix}WorkerStart`;
    $(workerId).addEventListener("input", () => updatePreview(vendor));
    $(startId).addEventListener("input", () => updatePreview(vendor));
    $(workerId).addEventListener("change", () => {
      const value = $(workerId).value.trim();
      if (workerIsTemplate(value)) return;
      const match = value.match(/^(.+?)\.(\d{1,6})$/);
      if (match) {
        $(startId).value = String(Number(match[2]));
        updatePreview(vendor);
      }
    });
  }
  for (const button of document.querySelectorAll(".token-row button")) {
    button.addEventListener("click", () => {
      const row = button.closest(".token-row");
      const target = $(row.dataset.target);
      const token = button.dataset.token;
      const start = target.selectionStart ?? target.value.length;
      const end = target.selectionEnd ?? target.value.length;
      target.setRangeText(token, start, end, "end");
      target.focus();
      target.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }

  $("filters").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    state.filter = button.dataset.filter;
    for (const item of $("filters").querySelectorAll("button")) {
      item.classList.toggle("active", item === button);
    }
    render();
  });

  $("searchInput").addEventListener("input", (event) => {
    state.search = event.target.value;
    render();
  });

  $("checkAll").addEventListener("change", (event) => {
    const visible = visibleMiners();
    for (const miner of visible) {
      if (event.target.checked) state.selected.add(miner.ip);
      else state.selected.delete(miner.ip);
    }
    render();
  });

  $("btnSelectAll").addEventListener("click", () => {
    const visible = visibleMiners();
    const allSelected = visible.length > 0 && visible.every((miner) => state.selected.has(miner.ip));
    for (const miner of visible) {
      if (allSelected) state.selected.delete(miner.ip);
      else state.selected.add(miner.ip);
    }
    render();
  });

  $("fleetBody").addEventListener("change", (event) => {
    const checkbox = event.target.closest(".row-check");
    if (!checkbox) return;
    toggleMiner(checkbox.dataset.ip, checkbox.checked);
  });

  $("fleetBody").addEventListener("click", (event) => {
    const details = event.target.closest("[data-action='details']");
    if (details) {
      event.preventDefault();
      openMinerDetail(details.dataset.ip);
      return;
    }
    const refresh = event.target.closest("[data-action='refresh']");
    if (refresh) {
      event.preventDefault();
      refreshIps([refresh.dataset.ip], `Refreshing ${refresh.dataset.ip}`);
      return;
    }
    if (event.target.closest("a, button, input, select, textarea, label")) return;
    if (window.getSelection()?.toString()) return;
    const row = event.target.closest("tr[data-ip]");
    if (row) openMinerUi(row.dataset.ip);
  });

  for (const header of document.querySelectorAll("th.sortable")) {
    header.addEventListener("click", () => {
      const key = header.dataset.sort;
      if (!key) return;
      if (state.sortKey === key) {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      } else {
        state.sortKey = key;
        state.sortDir = key === "hashrate" ? "desc" : "asc";
      }
      render();
    });
  }

  for (const vendor of VENDOR_KEYS) {
    const { prefix, noun } = vendorMeta(vendor);
    const base = `btnApply${prefix[0].toUpperCase()}${prefix.slice(1)}`;
    $(`${base}Selected`).addEventListener("click", () => requestApply(vendor, "selected"));
    $(`${base}All`).addEventListener("click", () => requestApply(vendor, "all"));
  }

  $("btnLive").addEventListener("click", toggleAutoRefresh);
  $("btnMinerClose").addEventListener("click", () => $("minerDialog").close());
  $("btnMinerDone").addEventListener("click", () => $("minerDialog").close());
  $("minerDialog").addEventListener("cancel", () => {
    state.detailIp = null;
  });
  $("minerDialog").addEventListener("close", () => {
    state.detailIp = null;
  });
  $("btnMinerRefresh").addEventListener("click", refreshDetail);
  $("btnMinerOpen").addEventListener("click", () => {
    const ip = $("btnMinerOpen").dataset.ip || state.detailIp;
    if (ip) openMinerUi(ip);
  });

  $("btnConfirmCancel").addEventListener("click", () => {
    state.pendingApply = null;
    $("confirmDialog").close();
  });
  $("btnConfirmApply").addEventListener("click", deployPending);
  $("confirmDialog").addEventListener("cancel", () => {
    state.pendingApply = null;
  });

  $("btnJobClose").addEventListener("click", () => $("jobDialog").close());
  $("btnJobDone").addEventListener("click", () => $("jobDialog").close());
  $("jobDialog").addEventListener("cancel", (event) => {
    if ($("btnJobClose").disabled) event.preventDefault();
  });

  $("btnClearActivity").addEventListener("click", () => {
    state.activity = [];
    renderActivity();
  });

  renderActivity();
  credsToInputs();
}

/* --------------------------------------------------------------------- boot */

bindEvents();
updateMonitorStamp();
loadNetwork();
loadMiners().finally(() => scheduleMonitor(2500));
