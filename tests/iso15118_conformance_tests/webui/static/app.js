/* ===========================================================================
 * ISO 15118 Conformance Tester — frontend controller.
 *
 * One EventSource on /api/events?since=0. Every piece of live state is
 * reconstructed from the replayed ring buffer, so a mid-run refresh restores
 * counters, the executed-tests table, the console and an open prompt modal.
 *
 * SSE event types consumed (obj.event):
 *   run_start, collection, test_start, log, phase, test_end,
 *   prompt, prompt_answered, run_end,               (harness / events.jsonl)
 *   runner_log, run_finished, report_ready, report_error, conn_status (web)
 * =========================================================================== */
"use strict";

/* ------------------------------- helpers -------------------------------- */
const $  = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const el = (tag, cls, txt) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (txt != null) n.textContent = txt;
  return n;
};
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* empty body ok */ }
  return { ok: res.ok, status: res.status, data };
}

function toast(msg, isErr) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), 4200);
}

/* ----------------------------- app state -------------------------------- */
const PHASE = { IDLE: "IDLE", STARTING: "STARTING", RUNNING: "RUNNING",
                STOPPING: "STOPPING", REPORTING: "REPORTING" };

/* Hardware connectivity only — run pacing (settle_s) and the SUT report
 * identification moved into the DUT capability profile. */
const DEFAULT_SETTINGS = {
  mqtt_host: "127.0.0.1",
  mqtt_port: 1883,           // real ChargeBridge deployment — never 1884
  ev_iface: "cb_plc_ev",
  ev_bsp_module: "ev_bsp",
};

const S = {
  phase: PHASE.IDLE,
  runId: null,
  auth: "free",             // constant — the AUTHORIZATION toggle was removed
  override: false,          // "run anyway" past red LEDs

  applicability: null,      // capability schema from GET /api/tests (or null on old servers)
  profile: null,            // DUT capability declaration (PICS/PIXIT), persisted
  profileDraft: null,       // working copy while the capability page is open
  naDecl: new Map(),        // nodeid -> pics reason for non-applicable TCs

  catalog: [],              // [{nodeid, tc_id, group, modes, title, family, slow, pnc}]
  byId: new Map(),          // nodeid -> meta
  sections: [],             // [{label, family}]
  groupOrder: [],           // canonical group ordering
  selected: new Set(),      // nodeids
  collapsedGroups: new Set(),
  treeFilter: "",

  results: new Map(),       // nodeid -> {status, verdict, duration}
  runOrder: [],             // nodeids in test_start order
  runTotal: 0,              // collection size for the active run

  conn: { broker: "unknown", plc_tap: "unknown", ev_bsp: "unknown" },

  logs: [],                 // {node, level, msg, runner}
  consoleFilter: null,      // nodeid or null
  autoscroll: true,

  prompt: null,             // {id, text, timeout_s, deadline}
  runStartTs: null,
  settings: loadSettings(),

  _seenAnyEvent: false,
};

/* S.mode is an alias of the profile's transfer_mode: the whole app reads/writes
 * S.mode (ac|dc); the value lives in the persisted capability profile. */
Object.defineProperty(S, "mode", {
  enumerable: true,
  get() { return (this.profile && this.profile.transfer_mode) || "dc"; },
  set(v) { if (this.profile) this.profile.transfer_mode = v; },
});
S.profile = loadProfile();

const LOG_CAP = 5000;

/* verdict → chip descriptor */
const VERDICT = {
  passed:       { cls: "chip-pass",   label: "PASS",   tile: "pass" },
  xpassed:      { cls: "chip-pass",   label: "PASS*",  tile: "pass" },
  failed:       { cls: "chip-fail",   label: "FAIL",   tile: "fail" },
  xfailed:      { cls: "chip-fail",   label: "FAIL*",  tile: "fail" },
  inconclusive: { cls: "chip-inconc", label: "INCONC", tile: "inconc" },
  skipped:      { cls: "chip-notrun", label: "N/A",    tile: "notrun" },
  running:      { cls: "chip-running",label: "RUNNING",tile: null },
};

/* ---------------------------- settings i/o ------------------------------ */
function loadSettings() {
  try {
    const raw = JSON.parse(localStorage.getItem("evct5118.settings") || "{}");
    return Object.assign({}, DEFAULT_SETTINGS, raw);
  } catch (_) { return Object.assign({}, DEFAULT_SETTINGS); }
}
function saveSettings(s) {
  S.settings = Object.assign({}, DEFAULT_SETTINGS, s);
  localStorage.setItem("evct5118.settings", JSON.stringify(S.settings));
}

/* ===================== CAPABILITY PROFILE (PICS/PIXIT) ================== */
/*
 * The server attaches an `applicability` bundle to GET /api/tests:
 *   { version, fields[], defaults{}, rules[] }.
 * The operator declares DUT capabilities in S.profile; every rule whose `when`
 * fails against the profile marks its TCs (or a whole group) as Not Applicable.
 * Old servers omit the bundle → S.applicability stays null and nothing is N/A.
 */
function loadProfile() {
  let raw = {};
  try { raw = JSON.parse(localStorage.getItem("evct5118.profile") || "{}") || {}; }
  catch (_) { raw = {}; }
  migrateLegacySettings(raw);
  return normalizeProfile(raw);
}

/* One-time migration: settle_s and the SUT identification used to live in the
 * settings drawer (evct5118.settings). If the stored profile predates the move
 * (no sut_manufacturer key), seed it from any legacy values. Once the profile
 * is saved (with the key present, possibly ""), this never runs again. */
function migrateLegacySettings(raw) {
  if (!raw || typeof raw !== "object" || ("sut_manufacturer" in raw)) return;
  let legacy = {};
  try { legacy = JSON.parse(localStorage.getItem("evct5118.settings") || "{}") || {}; }
  catch (_) { return; }
  const MAP = { sut_manufacturer: "sut_manufacturer", sut_model: "sut_model",
                sut_version: "sut_software_version",  // renamed key
                sut_serial: "sut_serial", sut_notes: "sut_notes" };
  for (const [from, to] of Object.entries(MAP)) {
    const v = legacy[from];
    if (typeof v === "string" && v.trim()) raw[to] = v.trim();
  }
  const st = Number(legacy.settle_s);
  if (legacy.settle_s !== undefined && legacy.settle_s !== "" && Number.isFinite(st)) raw.settle_s = st;
}
function saveProfile() {
  localStorage.setItem("evct5118.profile", JSON.stringify(S.profile || {}));
}
function copyProfile(p) {
  try { return JSON.parse(JSON.stringify(p || {})); } catch (_) { return {}; }
}

/* Coerce an arbitrary object into a valid profile: unknown keys dropped, each
 * field normalized to its type (multi → filtered to options; choice → must be a
 * listed option, else default; bool → coerced). Without a schema, keep the raw
 * object but guarantee a legal transfer_mode. */
function normalizeProfile(raw) {
  raw = (raw && typeof raw === "object") ? raw : {};
  const app = S.applicability;
  if (!app || !Array.isArray(app.fields)) {
    const p = copyProfile(raw);
    if (p.transfer_mode !== "ac" && p.transfer_mode !== "dc") p.transfer_mode = "dc";
    return p;
  }
  const defaults = app.defaults || {};
  const out = {};
  for (const f of app.fields) {
    const def = defaults[f.key];
    let v = (f.key in raw) ? raw[f.key] : def;
    if (f.type === "multi") {
      const opts = f.options || [];
      v = Array.isArray(v) ? v.filter(x => opts.includes(x)) : [];
    } else if (f.type === "choice") {
      if (!(f.options || []).includes(v)) v = def;
    } else if (f.type === "bool") {
      v = !!v;
    } else if (f.type === "text") {
      v = String(v == null ? "" : v).trim().slice(0, 400);
    } else if (f.type === "number") {
      // mirror Python float(): "", null, arrays raise there → keep the default
      const bad = v == null || Array.isArray(v) || (typeof v === "string" && v.trim() === "");
      const n = bad ? NaN : Number(v);
      if (Number.isFinite(n)) {
        const lo = ("min" in f) ? f.min : -Infinity;
        const hi = ("max" in f) ? f.max : Infinity;
        v = Math.min(Math.max(n, lo), hi);
      } else {
        v = def;
      }
    }
    out[f.key] = v;
  }
  return out;
}

/* Condition mini-language evaluator. Missing profile keys fall back to the
 * schema defaults. */
function evalCond(cond, profile) {
  if (!cond || typeof cond !== "object") return true;
  const defaults = (S.applicability && S.applicability.defaults) || {};
  const get = (k) => (profile && k in profile) ? profile[k] : defaults[k];
  if ("all" in cond) return (cond.all || []).every(c => evalCond(c, profile));
  if ("any" in cond) return (cond.any || []).some(c => evalCond(c, profile));
  if ("not" in cond) return !evalCond(cond.not, profile);
  if ("has" in cond)  { const [k, v] = cond.has;  const a = get(k); return Array.isArray(a) && a.includes(v); }
  if ("only" in cond) { const [k, v] = cond.only; const a = get(k); return Array.isArray(a) && a.length === 1 && a[0] === v; }
  if ("eq" in cond)   { const [k, v] = cond.eq;   return get(k) === v; }
  return true;
}

/* A rule matches a TC when its tc_id is listed in rule.tcs OR its group equals
 * rule.group. A TC is applicable iff EVERY matching rule's `when` holds; a TC
 * with no matching rules is always applicable. */
function ruleMatchesTest(rule, t) {
  if (rule.tcs) return rule.tcs.includes(t.tc_id);
  if (rule.group) return t.group === rule.group;
  return false;
}
function computeNaDecl() {
  S.naDecl = new Map();
  const app = S.applicability;
  if (!app || !Array.isArray(app.rules)) return;
  for (const t of S.catalog) {
    for (const rule of app.rules) {
      if (!ruleMatchesTest(rule, t)) continue;
      if (!evalCond(rule.when, S.profile)) {
        S.naDecl.set(t.nodeid, rule.pics || "Not applicable for the declared DUT profile.");
        break;   // first failing rule wins
      }
    }
  }
}
function isNa(t) { return S.naDecl.has(t.nodeid); }

/* ================================ TREE ================================== */
/* A test applies to the current run when its transfer mode matches. Whether it
 * is *applicable* to the declared DUT (the rule engine) is tracked separately in
 * S.naDecl and rendered as greyed "N/A" rows. */
function testApplies(t) {
  return Array.isArray(t.modes) && t.modes.includes(S.mode);
}

function initSelection() {
  S.selected.clear();
  for (const t of S.catalog) {
    if (testApplies(t) && !isNa(t)) S.selected.add(t.nodeid);
  }
}

/* group tests into sections → groups, honouring group_order / section order */
function buildTreeModel() {
  const famOrder = S.sections.map(s => s.family);
  const groupIdx = new Map(S.groupOrder.map((g, i) => [g, i]));
  const model = S.sections.map(s => ({ label: s.label, family: s.family, groups: new Map() }));
  const secByFam = new Map(model.map(m => [m.family, m]));

  for (const t of S.catalog) {
    const sec = secByFam.get(t.family) || model[0];
    if (!sec.groups.has(t.group)) sec.groups.set(t.group, []);
    sec.groups.get(t.group).push(t);
  }
  for (const sec of model) {
    sec.groupList = Array.from(sec.groups.entries())
      .sort((a, b) => (groupIdx.has(a[0]) ? groupIdx.get(a[0]) : 999) -
                      (groupIdx.has(b[0]) ? groupIdx.get(b[0]) : 999));
    for (const [, arr] of sec.groupList) arr.sort(tcCompare);
  }
  void famOrder;
  return model;
}

/* Standard document order within a procedure group: the -4/-5 documents list a
 * procedure's TCs in applicability-class blocks — common (CMN) first, then AC,
 * then DC — numerically within each block. */
const SCOPE_RANK = { CMN: 0, AC: 1, DC: 2 };
const TC_ID_RE = /^TC_[A-Z0-9]+_([A-Z]+)_[A-Z]+_.+?_(\d+)$/;
function tcCompare(a, b) {
  const ma = TC_ID_RE.exec(a.tc_id || ""), mb = TC_ID_RE.exec(b.tc_id || "");
  const sa = ma ? (SCOPE_RANK[ma[1]] ?? 3) : 3, sb = mb ? (SCOPE_RANK[mb[1]] ?? 3) : 3;
  if (sa !== sb) return sa - sb;
  const na = ma ? parseInt(ma[2], 10) : 0, nb = mb ? parseInt(mb[2], 10) : 0;
  if (na !== nb) return na - nb;
  return (a.tc_id || "").localeCompare(b.tc_id || "");
}

function matchesFilter(t) {
  if (!S.treeFilter) return true;
  const f = S.treeFilter.toLowerCase();
  return (t.tc_id || "").toLowerCase().includes(f) ||
         (t.title || "").toLowerCase().includes(f);
}

function makeCbx(stateName) {
  const c = el("span", "cbx");
  if (stateName === "checked") c.classList.add("checked");
  else if (stateName === "indeterminate") c.classList.add("indeterminate");
  return c;
}

function verdictChip(verdict) {
  const v = VERDICT[verdict];
  if (!v) return null;
  return el("span", "chip " + v.cls, v.label);
}

function renderTree() {
  const root = $("#tree");
  root.textContent = "";
  if (!S.catalog.length) {
    root.appendChild(el("div", "tree-empty", "Catalog unavailable."));
    return;
  }
  const model = buildTreeModel();

  for (const sec of model) {
    // tests in this section that match the current mode; N/A ones are excluded
    // from the ALL selector but cleared by NONE.
    const secModeTests = [];
    for (const [, arr] of sec.groupList) for (const t of arr) if (testApplies(t)) secModeTests.push(t);
    const secSelectable = secModeTests.filter(t => !isNa(t));

    const head = el("div", "tree-section-head");
    head.appendChild(el("span", "tree-section-title", sec.label));
    const sel = el("div", "section-selectors");
    const allBtn = el("button", "mini-link", "ALL");
    const noneBtn = el("button", "mini-link", "NONE");
    allBtn.onclick = () => { secSelectable.forEach(t => S.selected.add(t.nodeid)); refreshSelection(); };
    noneBtn.onclick = () => { secModeTests.forEach(t => S.selected.delete(t.nodeid)); refreshSelection(); };
    sel.appendChild(allBtn); sel.appendChild(noneBtn);
    head.appendChild(sel);
    root.appendChild(head);

    for (const [group, arr] of sec.groupList) {
      const modeTests = arr.filter(testApplies);              // mode-matched (incl. N/A)
      const applicable = modeTests.filter(t => !isNa(t));     // counted / toggled set
      const visible = modeTests.filter(matchesFilter);        // rendered rows (incl. N/A)
      if (!visible.length) continue;

      const collapsed = S.collapsedGroups.has(group);
      const gWrap = el("div", "tree-group");
      const gHead = el("div", "tree-group-head");
      const caret = el("span", "group-caret" + (collapsed ? " collapsed" : ""), "▼");
      const gcbx = groupCheckbox(applicable);
      const gname = el("span", "group-name", group);
      const gcount = el("span", "group-count",
        `${applicable.filter(t => S.selected.has(t.nodeid)).length}/${applicable.length}`);

      gcbx.onclick = (e) => {
        e.stopPropagation();
        const allSel = applicable.length > 0 && applicable.every(t => S.selected.has(t.nodeid));
        if (allSel) modeTests.forEach(t => S.selected.delete(t.nodeid));   // deselect clears N/A too
        else applicable.forEach(t => S.selected.add(t.nodeid));            // select only non-N/A
        refreshSelection();
      };
      gHead.onclick = () => {
        collapsed ? S.collapsedGroups.delete(group) : S.collapsedGroups.add(group);
        renderTree();
      };
      gHead.appendChild(caret); gHead.appendChild(gcbx);
      gHead.appendChild(gname); gHead.appendChild(gcount);
      gWrap.appendChild(gHead);

      if (!collapsed) {
        for (const t of visible) gWrap.appendChild(renderTcRow(t));
      }
      root.appendChild(gWrap);
    }
  }
}

function groupCheckbox(applicable) {
  const sel = applicable.filter(t => S.selected.has(t.nodeid)).length;
  if (sel === 0) return makeCbx("unchecked");
  if (sel === applicable.length) return makeCbx("checked");
  return makeCbx("indeterminate");
}

function renderTcRow(t) {
  const na = isNa(t);
  const row = el("div", "tree-tc" + (na ? " tc-na" : ""));
  row.dataset.nodeid = t.nodeid;
  const cbx = makeCbx(S.selected.has(t.nodeid) ? "checked" : "unchecked");
  cbx.onclick = (e) => {
    e.stopPropagation();
    S.selected.has(t.nodeid) ? S.selected.delete(t.nodeid) : S.selected.add(t.nodeid);
    refreshSelection();
  };
  const id = el("span", "tc-id", t.tc_id);
  const title = el("span", "tc-title", t.title || "");
  title.title = t.title || "";
  row.title = na ? (S.naDecl.get(t.nodeid) || "") : (t.title || "");
  row.appendChild(cbx); row.appendChild(id); row.appendChild(title);

  if (na) {
    const badge = el("span", "na-badge", "N/A");
    badge.title = S.naDecl.get(t.nodeid) || "";
    row.appendChild(badge);
  }

  const r = S.results.get(t.nodeid);
  if (r) {
    const chip = verdictChip(r.status);
    if (chip) { chip.classList.add("tc-chip"); row.appendChild(chip); }
  }
  row.onclick = () => {
    S.selected.has(t.nodeid) ? S.selected.delete(t.nodeid) : S.selected.add(t.nodeid);
    refreshSelection();
  };
  return row;
}

/* lightweight refresh: re-render tree + badge + run button */
function refreshSelection() {
  renderTree();
  updateSelectedBadge();
  updateRunButton();
}

function updateSelectedBadge() {
  $("#selected-badge").textContent = `${S.selected.size} SELECTED`;
}

/* =========================== CONTROL STRIP ============================== */
function setMode(mode) {
  if (mode !== "ac" && mode !== "dc") return;
  if (mode === S.mode) return;
  S.mode = mode;             // writes S.profile.transfer_mode via the accessor
  saveProfile();
  computeNaDecl();
  // deselect tests that no longer apply (wrong mode or now-N/A)
  for (const t of S.catalog) if (!testApplies(t) || isNa(t)) S.selected.delete(t.nodeid);
  updateProfileSummary();
  refreshSelection();
}
/* ================== CAPABILITY PROFILE PAGE + SUMMARY =================== */
function updateProfileSummary() {
  const chip = $("#profile-summary");
  if (!chip) return;
  const p = S.profile || {};
  const parts = [String(p.transfer_mode || "dc").toUpperCase()];
  const po = Array.isArray(p.payment_options) ? p.payment_options : [];
  const pay = [];
  if (po.includes("ExternalPayment")) pay.push("EIM");
  if (po.includes("Contract")) pay.push("PnC");
  parts.push(pay.join("+") || "—");
  const ts = Array.isArray(p.transport_security) ? p.transport_security : [];
  const tr = [];
  if (ts.includes("tcp")) tr.push("TCP");
  if (ts.includes("tls")) tr.push("TLS");
  parts.push(tr.join("+") || "—");
  chip.textContent = parts.join(" · ");
}

function openProfilePage() {
  S.profileDraft = copyProfile(S.profile);
  renderProfileForm();
  $("#profile-scrim").classList.remove("hidden");
  $("#profile-page").classList.remove("hidden");
}
function closeProfilePage() {
  $("#profile-scrim").classList.add("hidden");
  $("#profile-page").classList.add("hidden");
}

/* Render the whole form from applicability.fields — no hand-written inputs. */
function renderProfileForm() {
  const form = $("#profile-form");
  form.textContent = "";
  const app = S.applicability;
  if (!app || !Array.isArray(app.fields) || !app.fields.length) {
    form.appendChild(el("div", "profile-note",
      "This server does not provide the capability schema (PICS/PIXIT). " +
      "All tests remain applicable."));
    return;
  }
  const draft = S.profileDraft || (S.profileDraft = copyProfile(S.profile));
  const order = [];
  const bySection = new Map();
  for (const f of app.fields) {
    if (!bySection.has(f.section)) { bySection.set(f.section, []); order.push(f.section); }
    bySection.get(f.section).push(f);
  }
  for (const section of order) {
    form.appendChild(el("div", "drawer-section-title profile-section-title", section));
    const grid = el("div", "profile-grid");
    for (const f of bySection.get(section)) grid.appendChild(renderProfileField(f, draft));
    form.appendChild(grid);
  }
}

function renderProfileField(f, draft) {
  const wrap = el("div", "profile-field");
  wrap.appendChild(el("span", "profile-field-label", f.label));

  if (f.type === "choice") {
    const seg = el("div", "segmented profile-seg");
    for (const opt of (f.options || [])) {
      const b = el("button", "seg" + (draft[f.key] === opt ? " active" : ""), String(opt).toUpperCase());
      b.type = "button";
      b.onclick = () => { draft[f.key] = opt; renderProfileForm(); };
      seg.appendChild(b);
    }
    wrap.appendChild(seg);
  } else if (f.type === "multi") {
    const box = el("div", "profile-opts");
    const cur = Array.isArray(draft[f.key]) ? draft[f.key] : [];
    for (const opt of (f.options || [])) {
      const on = cur.includes(opt);
      const row = el("div", "profile-check" + (on ? " on" : ""));
      row.appendChild(makeCbx(on ? "checked" : "unchecked"));
      row.appendChild(el("span", "profile-check-lbl", opt));
      row.onclick = () => {
        let a = Array.isArray(draft[f.key]) ? draft[f.key].slice() : [];
        a = a.includes(opt) ? a.filter(x => x !== opt) : a.concat(opt);
        draft[f.key] = a; renderProfileForm();
      };
      box.appendChild(row);
    }
    wrap.appendChild(box);
  } else if (f.type === "text") {
    const inp = document.createElement("input");
    inp.type = "text"; inp.className = "profile-input";
    inp.spellcheck = false; inp.autocomplete = "off"; inp.maxLength = 400;
    inp.value = draft[f.key] != null ? String(draft[f.key]) : "";
    inp.oninput = () => { draft[f.key] = inp.value; };   // normalized on APPLY
    wrap.appendChild(inp);
  } else if (f.type === "number") {
    const inp = document.createElement("input");
    inp.type = "number"; inp.className = "profile-input profile-input-num";
    if ("min" in f) inp.min = f.min;
    if ("max" in f) inp.max = f.max;
    inp.step = "any";
    inp.value = draft[f.key] != null ? String(draft[f.key]) : "";
    inp.oninput = () => { draft[f.key] = inp.value; };   // clamped on APPLY
    wrap.appendChild(inp);
  } else { // bool
    const on = !!draft[f.key];
    const row = el("div", "profile-check profile-bool" + (on ? " on" : ""));
    row.appendChild(makeCbx(on ? "checked" : "unchecked"));
    row.appendChild(el("span", "profile-check-lbl", on ? "Enabled" : "Disabled"));
    row.onclick = () => { draft[f.key] = !draft[f.key]; renderProfileForm(); };
    wrap.appendChild(row);
  }

  if (f.pics) wrap.appendChild(el("div", "profile-pics", f.pics));
  if (f.hint) wrap.appendChild(el("div", "profile-hint", f.hint));
  return wrap;
}

/* APPLY: commit the draft, recompute N/A, drop now-N/A selections, refresh. */
function applyProfile() {
  S.profile = normalizeProfile(S.profileDraft || {});
  saveProfile();
  computeNaDecl();
  for (const t of S.catalog) if (!testApplies(t) || isNa(t)) S.selected.delete(t.nodeid);
  updateProfileSummary();
  refreshSelection();
  closeProfilePage();
  toast("Capability profile applied.");
}
function resetProfileDraft() {
  S.profileDraft = S.applicability ? copyProfile(S.applicability.defaults) : { transfer_mode: "dc" };
  renderProfileForm();
}
function exportProfile() {
  const data = JSON.stringify(S.profileDraft || S.profile || {}, null, 2);
  const blob = new Blob([data], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = "dut-profile.json";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function importProfileFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    let parsed;
    try { parsed = JSON.parse(String(reader.result)); }
    catch (_) { toast("Import failed: not valid JSON.", true); return; }
    S.profileDraft = normalizeProfile(parsed);
    renderProfileForm();
    toast("Profile imported — review and APPLY.");
  };
  reader.onerror = () => toast("Import failed: could not read file.", true);
  reader.readAsText(file);
}

function connAllUp() {
  return ["broker", "plc_tap", "ev_bsp"].every(k => S.conn[k] === "up");
}

function updateRunButton() {
  const runBtn = $("#btn-run");
  const stopBtn = $("#btn-stop");
  const guard = $("#run-guard");
  const busy = S.phase !== PHASE.IDLE;

  stopBtn.classList.toggle("hidden", !(S.phase === PHASE.RUNNING || S.phase === PHASE.STARTING || S.phase === PHASE.STOPPING));
  runBtn.classList.toggle("hidden", S.phase === PHASE.RUNNING || S.phase === PHASE.STARTING || S.phase === PHASE.STOPPING);
  stopBtn.disabled = S.phase === PHASE.STOPPING;

  guard.classList.add("hidden");
  guard.textContent = "";

  if (busy) { runBtn.disabled = true; return; }

  if (S.selected.size === 0) {
    runBtn.disabled = true;
    guard.classList.remove("hidden");
    guard.textContent = "Select at least one test to run.";
    return;
  }
  if (!connAllUp() && !S.override) {
    runBtn.disabled = true;
    guard.classList.remove("hidden");
    const down = ["broker", "plc_tap", "ev_bsp"].filter(k => S.conn[k] !== "up")
      .map(k => ({ broker: "BROKER", plc_tap: "PLC TAP", ev_bsp: "EV BSP" }[k])).join(", ");
    guard.textContent = `Connection down: ${down}.`;
    const ov = el("span", "override", "run anyway");
    ov.onclick = () => { S.override = true; updateRunButton(); };
    guard.appendChild(ov);
    return;
  }
  runBtn.disabled = false;
}

/* ============================ STATE MACHINE ============================= */
const STATE_LABEL = {
  IDLE: "IDLE", STARTING: "STARTING", RUNNING: "RUNNING",
  STOPPING: "STOPPING", REPORTING: "REPORTING",
};
function setPhase(p) {
  S.phase = p;
  const ro = $("#state-readout");
  ro.className = "state-readout state-" + p.toLowerCase();
  $("#state-label").textContent = STATE_LABEL[p];
  updateRunButton();
  // elapsed timer runs only while a run is active
  if (p === PHASE.RUNNING || p === PHASE.STARTING || p === PHASE.STOPPING || p === PHASE.REPORTING) startElapsed();
  else stopElapsed();
}

/* ============================== COUNTERS =============================== */
function resetRunState() {
  S.results.clear();
  S.runOrder = [];
  S.runTotal = 0;
  S.logs = [];
  S.consoleFilter = null;
  S.autoscroll = true;
  renderConsole();
  updateConsoleFilterIndicator();
  renderExecTable();
  updateCounters();
}

function computeCounters() {
  const c = { pass: 0, fail: 0, inconc: 0, notrun: 0, queued: 0, running: 0 };
  for (const [, r] of S.results) {
    switch (r.status) {
      case "passed": case "xpassed": c.pass++; break;
      case "failed": case "xfailed": c.fail++; break;
      case "inconclusive": c.inconc++; break;
      case "skipped": c.notrun++; break;
      case "running": c.running++; break;
      case "queued": c.queued++; break;
    }
  }
  return c;
}

function updateCounters() {
  const c = computeCounters();
  const set = (id, val, tile) => {
    const node = $(id);
    node.textContent = val;
    const t = node.closest(".lcd-tile");
    if (t) t.classList.toggle("zero", val === 0);
    void tile;
  };
  set("#c-pass", c.pass); set("#c-fail", c.fail); set("#c-inconc", c.inconc);
  set("#c-notrun", c.notrun); set("#c-queued", c.queued);

  const total = S.runTotal || 0;
  const done = c.pass + c.fail + c.inconc + c.notrun;
  $("#progress-text").textContent = `${done} / ${total}`;
  const pct = total > 0 ? (done / total) * 100 : 0;
  $("#progress-bar").style.width = clamp(pct, 0, 100) + "%";
}

/* elapsed timer anchored to run_start ts */
function startElapsed() {
  if (S._elapsedTimer) return;
  const tick = () => {
    if (!S.runStartTs) { $("#elapsed").textContent = "00:00:00"; return; }
    const secs = Math.max(0, Math.floor(Date.now() / 1000 - S.runStartTs));
    const h = String(Math.floor(secs / 3600)).padStart(2, "0");
    const m = String(Math.floor((secs % 3600) / 60)).padStart(2, "0");
    const s = String(secs % 60).padStart(2, "0");
    $("#elapsed").textContent = `${h}:${m}:${s}`;
  };
  tick();
  S._elapsedTimer = setInterval(tick, 1000);
}
function stopElapsed() {
  if (S._elapsedTimer) { clearInterval(S._elapsedTimer); S._elapsedTimer = null; }
}

/* =========================== EXECUTED TABLE ============================= */
function renderExecTable() {
  const body = $("#exec-body");
  body.textContent = "";
  if (!S.runOrder.length) {
    const tr = el("tr", "table-empty-row");
    const td = el("td", "table-empty", "No tests executed yet.");
    td.colSpan = 4; tr.appendChild(td); body.appendChild(tr);
    return;
  }
  for (const nodeid of S.runOrder) {
    const r = S.results.get(nodeid) || { status: "running" };
    const meta = S.byId.get(nodeid) || {};
    const tr = el("tr");
    tr.dataset.nodeid = nodeid;
    if (S.consoleFilter === nodeid) tr.classList.add("row-active");

    const tdV = el("td", "col-verdict");
    const chip = verdictChip(r.status);
    if (chip) tdV.appendChild(chip);
    const tdTc = el("td", "col-tc");
    tdTc.appendChild(el("span", "exec-tc", meta.tc_id || nodeid));
    const tdTitle = el("td", "col-title");
    const tt = el("span", "exec-title", meta.title || "");
    tt.title = meta.title || nodeid;
    tdTitle.appendChild(tt);
    const tdDur = el("td", "col-dur", r.duration != null ? r.duration.toFixed(1) + "s" : "");

    tr.appendChild(tdV); tr.appendChild(tdTc); tr.appendChild(tdTitle); tr.appendChild(tdDur);
    tr.onclick = () => setConsoleFilter(S.consoleFilter === nodeid ? null : nodeid);
    body.appendChild(tr);
  }
}

/* ============================== CONSOLE ================================= */
function setConsoleFilter(nodeid) {
  S.consoleFilter = nodeid;
  // ensure console expanded when focusing a test
  if (nodeid) $("#console-panel").classList.add("expanded");
  updateConsoleFilterIndicator();
  renderExecTable();       // active-row highlight
  renderConsole();
}
function updateConsoleFilterIndicator() {
  const ind = $("#console-filter-ind");
  if (!S.consoleFilter) { ind.classList.add("hidden"); return; }
  const meta = S.byId.get(S.consoleFilter);
  ind.classList.remove("hidden");
  $(".console-filter-label", ind).textContent = "FILTER: " + (meta ? meta.tc_id : S.consoleFilter);
}

function logVisible(line) {
  return !S.consoleFilter || line.node === S.consoleFilter;
}

function appendLog(line) {
  S.logs.push(line);
  if (S.logs.length > LOG_CAP) S.logs.splice(0, S.logs.length - LOG_CAP);
  if (logVisible(line)) {
    const c = $("#console");
    c.appendChild(logNode(line));
    while (c.childElementCount > LOG_CAP) c.removeChild(c.firstChild);
    if (S.autoscroll) c.scrollTop = c.scrollHeight;
  }
}

function logNode(line) {
  const d = el("div", "log-line lvl-" + (line.level || "INFO") + (line.runner ? " runner" : ""));
  const meta = S.byId.get(line.node);
  const tag = line.runner ? "runner" : (meta ? meta.tc_id : (line.node ? line.node.split("::").pop() : ""));
  if (tag) d.appendChild(el("span", "lg-node", tag));
  d.appendChild(el("span", "lg-lvl", line.runner ? "RUN" : (line.level || "INFO")));
  d.appendChild(el("span", "lg-msg", line.msg));
  return d;
}

function renderConsole() {
  const c = $("#console");
  c.textContent = "";
  for (const line of S.logs) if (logVisible(line)) c.appendChild(logNode(line));
  if (S.autoscroll) c.scrollTop = c.scrollHeight;
}

/* ============================ CONN / LEDS ============================== */
function normConn(v) {
  if (v === true) return "up";
  if (v === false) return "down";
  if (v === "checking" || v === "up" || v === "down") return v;
  return "unknown";
}
function applyConn(obj) {
  for (const k of ["broker", "plc_tap", "ev_bsp"]) {
    if (k in obj) S.conn[k] = normConn(obj[k]);
  }
  renderLeds();
  updateRunButton();
}
function renderLeds() {
  for (const item of $$("#led-cluster .led-item")) {
    const k = item.dataset.conn;
    const led = $(".led", item);
    led.className = "led led-" + ({ up: "up", down: "down", checking: "checking" }[S.conn[k]] || "unknown");
  }
}

/* ============================ PROMPT MODAL ============================= */
function openPrompt(p) {
  S.prompt = { id: p.id, text: p.text, timeout_s: p.timeout_s,
               deadline: (p.ts ? p.ts : Date.now() / 1000) + (p.timeout_s || 0) };
  $("#prompt-text").textContent = p.text || "Operator action required.";
  $("#prompt-scrim").classList.remove("hidden");
  $("#prompt-modal").classList.remove("hidden");
  const btnC = $("#prompt-continue"), btnA = $("#prompt-abort");
  btnC.disabled = false; btnA.disabled = false;
  startPromptCountdown();
}
function closePrompt() {
  S.prompt = null;
  $("#prompt-scrim").classList.add("hidden");
  $("#prompt-modal").classList.add("hidden");
  if (S._promptTimer) { clearInterval(S._promptTimer); S._promptTimer = null; }
}
function startPromptCountdown() {
  if (S._promptTimer) clearInterval(S._promptTimer);
  const tick = () => {
    if (!S.prompt) return;
    const rem = Math.ceil(S.prompt.deadline - Date.now() / 1000);
    const cd = $("#prompt-countdown");
    if (rem <= 0) { cd.textContent = "TIMED OUT"; cd.style.color = "var(--fail)"; return; }
    cd.style.color = "";
    const m = String(Math.floor(rem / 60)).padStart(2, "0");
    const s = String(rem % 60).padStart(2, "0");
    cd.textContent = `${m}:${s}`;
  };
  tick();
  S._promptTimer = setInterval(tick, 250);
}
async function answerPrompt(answer) {
  if (!S.prompt) return;
  const id = S.prompt.id;
  $("#prompt-continue").disabled = true;
  $("#prompt-abort").disabled = true;
  const r = await api("POST", "/api/prompt/" + encodeURIComponent(id), { answer });
  if (!r.ok) {
    toast("Prompt answer rejected (" + r.status + ")", true);
    $("#prompt-continue").disabled = false;
    $("#prompt-abort").disabled = false;
    return;
  }
  // modal closes on prompt_answered / test_end from the stream
}

/* ============================ SSE DISPATCH ============================= */
function dispatch(obj) {
  S._seenAnyEvent = true;
  switch (obj.event) {

    case "run_start":
      S.runId = obj.run_id || S.runId;
      S.runStartTs = obj.ts || (Date.now() / 1000);
      if (obj.transfer_mode) setMode(obj.transfer_mode);
      // obj.auth is ignored: authorization is fixed to "free" (a replayed
      // history event may still carry auth:"operator" — tolerated, no UI)
      resetRunState();
      $("#run-id-badge").textContent = S.runId ? ("RUN " + shortRunId(S.runId)) : "";
      setPhase(PHASE.RUNNING);
      break;

    case "collection":
      S.runTotal = (obj.tests || []).length;
      S.results.clear();
      for (const t of (obj.tests || [])) {
        S.results.set(t.nodeid, { status: "queued" });
        if (!S.byId.has(t.nodeid)) {           // enrich table metadata for ad-hoc runs
          S.byId.set(t.nodeid, t);
        }
      }
      updateCounters();
      renderTree();
      break;

    case "test_start": {
      if (!S.results.has(obj.nodeid) || S.results.get(obj.nodeid).status === "queued") {
        if (!S.runOrder.includes(obj.nodeid)) S.runOrder.push(obj.nodeid);
      } else if (!S.runOrder.includes(obj.nodeid)) {
        S.runOrder.push(obj.nodeid);
      }
      S.results.set(obj.nodeid, { status: "running" });
      renderExecTable();
      updateCounters();
      updateTreeChip(obj.nodeid);
      break;
    }

    case "log":
      appendLog({ node: obj.nodeid, level: obj.level || "INFO", msg: obj.line || "" });
      break;

    case "runner_log":
      appendLog({ node: null, level: "INFO", msg: obj.line || obj.text || "", runner: true });
      break;

    case "phase":
      // per-phase outcome; table verdict resolves on test_end. Kept for completeness.
      break;

    case "test_end": {
      const status = obj.outcome || "passed";
      const prev = S.results.get(obj.nodeid) || {};
      S.results.set(obj.nodeid, { status, duration: obj.duration, longrepr: obj.longrepr });
      if (!S.runOrder.includes(obj.nodeid)) S.runOrder.push(obj.nodeid);
      void prev;
      renderExecTable();
      updateCounters();
      updateTreeChip(obj.nodeid);
      // an operator prompt is scoped to a test; a finished test closes it
      if (S.prompt) closePrompt();
      break;
    }

    case "prompt":
      openPrompt(obj);
      break;

    case "prompt_answered":
      if (S.prompt && (!obj.id || obj.id === S.prompt.id)) closePrompt();
      break;

    case "run_end":
      // pytest session finished; server still generates the report → REPORTING
      break;

    case "run_finished":
      if (S.phase !== PHASE.REPORTING && S.phase !== PHASE.IDLE) setPhase(PHASE.REPORTING);
      if (S.prompt) closePrompt();
      loadRuns();
      break;

    case "report_ready":
      setPhase(PHASE.IDLE);
      S.override = false;
      loadRuns();
      toast("Report ready" + (obj.run_id ? " for run " + shortRunId(obj.run_id) : ""));
      break;

    case "report_error":
      setPhase(PHASE.IDLE);
      S.override = false;
      loadRuns();
      toast("Report generation failed: " + (obj.error || "unknown"), true);
      break;

    case "conn_status":
      applyConn(obj);
      break;

    default:
      // ignore unknown event kinds forward-compatibly
      break;
  }
}

function shortRunId(id) { return String(id).replace(/[^0-9A-Za-z_-]/g, "").slice(-13); }

function updateTreeChip(nodeid) {
  const row = $(`.tree-tc[data-nodeid="${cssEsc(nodeid)}"]`);
  if (!row) return;
  const old = $(".tc-chip", row);
  if (old) old.remove();
  const r = S.results.get(nodeid);
  if (r) {
    const chip = verdictChip(r.status);
    if (chip) { chip.classList.add("tc-chip"); row.appendChild(chip); }
  }
}
function cssEsc(s) {
  if (window.CSS && CSS.escape) return CSS.escape(s);
  return String(s).replace(/["\\]/g, "\\$&");
}

/* ============================== EVENTS I/O ============================= */
let es = null;
function connectEvents() {
  if (es) es.close();
  es = new EventSource("/api/events?since=0");
  es.onmessage = (ev) => {
    if (!ev.data || ev.data[0] === ":") return;   // ignore keepalive comments
    let obj;
    try { obj = JSON.parse(ev.data); } catch (_) { return; }
    if (obj && obj.event) dispatch(obj);
  };
  es.onerror = () => {
    // browser auto-reconnects with Last-Event-ID; nothing to do
    $("#fw-line").textContent = "EVCT-5118 · FW 1.0.0 · STREAM RECONNECTING…";
    setTimeout(() => { $("#fw-line").textContent = fwLine(); }, 2500);
  };
  es.onopen = () => { $("#fw-line").textContent = fwLine(); };
}
function fwLine() {
  return `EVerest ISO 15118 CONFORMANCE SUITE · UI/${UI_VERSION}`;
}
const UI_VERSION = "1.0.0";

/* ============================ RUN CONTROL ============================= */
async function doRun() {
  if (S.selected.size === 0) return;
  const nodeids = S.catalog.filter(t => S.selected.has(t.nodeid) && testApplies(t)).map(t => t.nodeid);
  setPhase(PHASE.STARTING);
  const body = {
    nodeids,
    transfer_mode: S.mode,
    auth: "free",
    settings: {
      mqtt_host: S.settings.mqtt_host,
      mqtt_port: Number(S.settings.mqtt_port),
      ev_iface: S.settings.ev_iface,
      ev_bsp_module: S.settings.ev_bsp_module,
      // wire contract unchanged: the server keeps reading settle_s and sut.*
      // even though both now live in the DUT capability profile
      settle_s: Number(S.profile.settle_s),
      profile: S.profile,
      sut: {
        manufacturer: S.profile.sut_manufacturer || "",
        model: S.profile.sut_model || "",
        software_version: S.profile.sut_software_version || "",
        serial: S.profile.sut_serial || "",
        notes: S.profile.sut_notes || "",
      },
    },
  };
  const r = await api("POST", "/api/run", body);
  if (!r.ok) {
    setPhase(PHASE.IDLE);
    if (r.status === 409) toast("Runner busy or suite lock held (409).", true);
    else toast("Run rejected (" + r.status + ").", true);
    return;
  }
  if (r.data && r.data.run_id) S.runId = r.data.run_id;
  // RUNNING is entered on the run_start event
}

async function doStop() {
  setPhase(PHASE.STOPPING);
  const r = await api("POST", "/api/stop");
  if (!r.ok) toast("Stop failed (" + r.status + ").", true);
}

/* ============================== RUN HISTORY =========================== */
async function loadRuns() {
  const r = await api("GET", "/api/runs");
  if (!r.ok || !r.data) return;
  const runs = Array.isArray(r.data) ? r.data : (r.data.runs || []);
  renderRuns(runs);
}
function renderRuns(runs) {
  const wrap = $("#runs");
  wrap.textContent = "";
  if (!runs.length) { wrap.appendChild(el("div", "runs-empty", "No prior runs.")); return; }
  for (const run of runs) {
    const c = run.counters || run.counts || {};
    const card = el("div", "run-card");
    const top = el("div", "run-card-top");
    top.appendChild(el("span", "run-ts", run.ts_label || run.id || ""));
    top.appendChild(el("span", "run-tags",
      `${(run.transfer_mode || "").toUpperCase()} · ${(run.auth || "").toUpperCase()}`));
    card.appendChild(top);

    const counts = el("div", "run-counts");
    const mk = (cls, label, v) => {
      const s = el("span", "rc " + cls);
      s.appendChild(el("span", "", label + " " + (v || 0)));
      return s;
    };
    counts.appendChild(mk("rc-pass", "P", c.pass ?? c.passed));
    counts.appendChild(mk("rc-fail", "F", c.fail ?? c.failed));
    counts.appendChild(mk("rc-inconc", "I", c.inconc ?? c.inconclusive));
    counts.appendChild(mk("rc-notrun", "N", c.notrun ?? c.skipped));
    card.appendChild(counts);

    const links = el("div", "run-links");
    const base = "/api/runs/" + encodeURIComponent(run.id) + "/";
    links.appendChild(dlLink(base + "report.pdf", "PDF", run.has_pdf !== false));
    links.appendChild(dlLink(base + "report.html", "HTML", run.has_html !== false));
    links.appendChild(dlLink(base + "events.jsonl", "EVENTS", run.has_events !== false));
    const regen = el("button", "run-regen", "REGEN");
    regen.onclick = async () => {
      regen.disabled = true; regen.textContent = "…";
      const rr = await api("POST", "/api/runs/" + encodeURIComponent(run.id) + "/generate-report");
      regen.disabled = false; regen.textContent = "REGEN";
      toast(rr.ok ? "Regenerating report for " + shortRunId(run.id)
                  : "Regenerate failed (" + rr.status + ")", !rr.ok);
    };
    links.appendChild(regen);
    card.appendChild(links);
    wrap.appendChild(card);
  }
}
function dlLink(href, label, enabled) {
  const a = el("a", "run-link" + (enabled ? "" : " disabled"), label);
  if (enabled) { a.href = href; a.target = "_blank"; a.rel = "noopener"; }
  return a;
}

/* ============================== CATALOG =============================== */
async function loadTests() {
  const r = await api("GET", "/api/tests");
  if (!r.ok || !r.data) { $("#tree-empty").textContent = "Failed to load catalog."; return; }
  const d = r.data;
  S.catalog = d.tests || [];
  S.groupOrder = d.group_order || [];
  S.sections = d.sections || deriveSections(d);
  S.byId = new Map(S.catalog.map(t => [t.nodeid, t]));
  // capability schema (absent on old servers → nothing is N/A)
  S.applicability = (d.applicability && typeof d.applicability === "object") ? d.applicability : null;
  S.profile = normalizeProfile(S.profile);
  saveProfile();
  computeNaDecl();
  updateProfileSummary();
  initSelection();
  refreshSelection();
  if (d.stale) toast("Serving a cached (stale) test catalog.", true);
}
/* fall back to two canonical sections keyed by family if server omits them */
function deriveSections(d) {
  const fams = [];
  for (const t of (d.tests || [])) if (!fams.includes(t.family)) fams.push(t.family);
  const LABELS = { slac: "ISO 15118-5 — SLAC", v2g: "ISO 15118-4 — V2G MESSAGES" };
  const order = ["slac", "v2g"];
  fams.sort((a, b) => order.indexOf(a) - order.indexOf(b));
  return fams.map(f => ({ family: f, label: LABELS[f] || f.toUpperCase() }));
}

async function loadStatus() {
  const r = await api("GET", "/api/status");
  if (!r.ok || !r.data) return;
  const d = r.data;
  if (d.conn) applyConn(d.conn);
  if (d.transfer_mode) setMode(d.transfer_mode);
  // d.auth ignored — authorization is fixed to "free"
  // event replay is authoritative for run state; only seed if no events arrive
  if (d.state && !S._seenAnyEvent) {
    const p = PHASE[String(d.state).toUpperCase()];
    if (p) setPhase(p);
    if (d.run_id) { S.runId = d.run_id; $("#run-id-badge").textContent = "RUN " + shortRunId(d.run_id); }
  }
}

/* =============================== WIRING =============================== */
function wireUi() {
  $("#btn-run").onclick = doRun;
  $("#btn-stop").onclick = doStop;

  // capability profile page
  $("#btn-edit-profile").onclick = openProfilePage;
  $("#profile-close").onclick = closeProfilePage;
  $("#profile-scrim").onclick = closeProfilePage;
  $("#profile-apply").onclick = applyProfile;
  $("#profile-reset").onclick = resetProfileDraft;
  $("#profile-export").onclick = exportProfile;
  $("#profile-import").onclick = () => $("#profile-file").click();
  $("#profile-file").addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    importProfileFile(f);
    e.target.value = "";   // allow re-importing the same file
  });

  $("#tree-filter").addEventListener("input", (e) => { S.treeFilter = e.target.value.trim(); renderTree(); });

  // global select all / none: act on the visible set (applicable to the
  // current AC/DC mode AND matching an active filter)
  $("#btn-select-all").onclick = () => {
    for (const t of S.catalog) if (testApplies(t) && matchesFilter(t)) S.selected.add(t.nodeid);
    refreshSelection();
  };
  $("#btn-select-none").onclick = () => {
    for (const t of S.catalog) if (testApplies(t) && matchesFilter(t)) S.selected.delete(t.nodeid);
    refreshSelection();
  };

  // console
  $("#console-toggle").onclick = () => $("#console-panel").classList.toggle("expanded");
  $("#console-clear").onclick = () => { S.logs = []; renderConsole(); };
  $("#console-filter-clear").onclick = () => setConsoleFilter(null);
  $("#console-resume").onclick = () => {
    S.autoscroll = true;
    $("#console-resume").classList.add("hidden");
    const c = $("#console"); c.scrollTop = c.scrollHeight;
  };
  $("#console").addEventListener("scroll", () => {
    const c = $("#console");
    const atBottom = c.scrollHeight - c.scrollTop - c.clientHeight < 24;
    if (atBottom) { S.autoscroll = true; $("#console-resume").classList.add("hidden"); }
    else { S.autoscroll = false; $("#console-resume").classList.remove("hidden"); }
  });

  // settings drawer
  $("#btn-settings").onclick = openSettings;
  $("#settings-close").onclick = closeSettings;
  $("#settings-scrim").onclick = closeSettings;
  $("#settings-save").onclick = () => {
    saveSettings({
      mqtt_host: $("#set-mqtt-host").value.trim() || DEFAULT_SETTINGS.mqtt_host,
      mqtt_port: Number($("#set-mqtt-port").value) || DEFAULT_SETTINGS.mqtt_port,
      ev_iface: $("#set-ev-iface").value.trim() || DEFAULT_SETTINGS.ev_iface,
      ev_bsp_module: $("#set-ev-bsp").value.trim() || DEFAULT_SETTINGS.ev_bsp_module,
    });
    closeSettings();
    toast("Settings saved.");
  };
  $("#settings-reset").onclick = () => { fillSettings(DEFAULT_SETTINGS); };

  // prompt
  $("#prompt-continue").onclick = () => answerPrompt("continue");
  $("#prompt-abort").onclick = () => answerPrompt("abort");

  // run history
  $("#btn-refresh-runs").onclick = loadRuns;

  $("#fw-line").textContent = fwLine();
}

function openSettings() {
  fillSettings(S.settings);
  $("#settings-scrim").classList.remove("hidden");
  $("#settings-drawer").classList.remove("hidden");
}
function closeSettings() {
  $("#settings-scrim").classList.add("hidden");
  $("#settings-drawer").classList.add("hidden");
}
function fillSettings(s) {
  $("#set-mqtt-host").value = s.mqtt_host;
  $("#set-mqtt-port").value = s.mqtt_port;
  $("#set-ev-iface").value = s.ev_iface;
  $("#set-ev-bsp").value = s.ev_bsp_module;
}

/* ======================= LAYOUT / SPLITTERS ========================= */
/*
 * Two drag-to-resize splitters, implemented with pointer events:
 *   #v-splitter  — adjusts the left test-browser column width (--tree-w on #main)
 *   #h-splitter  — adjusts the console height (--console-h on #right-col);
 *                  inert while the console is collapsed (CSS hides it via :has)
 * Both sizes persist in localStorage under evct5118.layout and restore on boot.
 */
const LAYOUT_KEY = "evct5118.layout";
const TREE_MIN = 260, CONSOLE_MIN = 120, MONITOR_MIN = 180;

function loadLayout() {
  try { return JSON.parse(localStorage.getItem(LAYOUT_KEY) || "{}") || {}; }
  catch (_) { return {}; }
}
function saveLayout(patch) {
  localStorage.setItem(LAYOUT_KEY, JSON.stringify(Object.assign(loadLayout(), patch)));
}
function treeMax() { return Math.round(window.innerWidth * 0.6); }

function applyTreeWidth(px) {
  const w = Math.round(clamp(px, TREE_MIN, treeMax()));
  $("#main").style.setProperty("--tree-w", w + "px");
  return w;
}
function applyConsoleHeight(px) {
  const avail = $("#right-col").clientHeight;
  const hi = Math.max(CONSOLE_MIN, avail - MONITOR_MIN);
  const h = Math.round(clamp(px, CONSOLE_MIN, hi));
  $("#right-col").style.setProperty("--console-h", h + "px");
  return h;
}

function restoreLayout() {
  const lay = loadLayout();
  if (Number.isFinite(lay.tree_w)) applyTreeWidth(lay.tree_w);
  if (Number.isFinite(lay.console_h)) {
    $("#right-col").style.setProperty("--console-h",
      Math.round(clamp(lay.console_h, CONSOLE_MIN, 4000)) + "px");
  }
}

function beginDrag(e, axis, onMove, onEnd) {
  e.preventDefault();
  const splitter = e.currentTarget;
  splitter.classList.add("active");
  document.body.classList.add("dragging");
  document.body.style.cursor = axis === "x" ? "col-resize" : "row-resize";
  const move = (ev) => onMove(ev);
  const up = (ev) => {
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", up);
    splitter.classList.remove("active");
    document.body.classList.remove("dragging");
    document.body.style.cursor = "";
    if (onEnd) onEnd(ev);
  };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", up);
}

function setupSplitters() {
  $("#v-splitter").addEventListener("pointerdown", (e) => {
    const startX = e.clientX;
    const startW = $("#tree-panel").getBoundingClientRect().width;
    let last = startW;
    beginDrag(e, "x",
      (ev) => { last = applyTreeWidth(startW + (ev.clientX - startX)); },
      () => saveLayout({ tree_w: last }));
  });

  $("#h-splitter").addEventListener("pointerdown", (e) => {
    if (!$("#console-panel").classList.contains("expanded")) return;   // inert when collapsed
    const startY = e.clientY;
    const startH = $("#console-panel").getBoundingClientRect().height;
    let last = startH;
    beginDrag(e, "y",
      (ev) => { last = applyConsoleHeight(startH - (ev.clientY - startY)); },
      () => saveLayout({ console_h: last }));
  });
}

/* ================================ BOOT =============================== */
async function boot() {
  wireUi();
  restoreLayout();
  setupSplitters();
  updateProfileSummary();
  renderLeds();
  updateCounters();          // dim the zero wells before any run
  setPhase(PHASE.IDLE);
  // status + catalog + runs first, then attach the live stream (replay reconstructs)
  await Promise.all([loadStatus(), loadTests(), loadRuns()]);
  connectEvents();
}

document.addEventListener("DOMContentLoaded", boot);
