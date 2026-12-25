import { I18n } from "./i18n.js";
import { StatisticsController } from "./stats.js";
import { WeekliesController } from "./weeklies.js";
import { PlayersController } from "./players.js";
import { SettingsController } from "./settings.js";
import { LinksController } from "./links.js";
import { TelemetryController } from "./telemetry.js";
import { UpdateController } from "./update.js";
import { FeedbackController } from "./feedback.js";
import { GuideController } from "./guide.js";

const invoke = window.__TAURI__.core.invoke;
const listen = window.__TAURI__.event.listen;

const VERSION = "2026.12.26.2";
const FONT_STEPS = [85, 90, 100, 110, 125, 140, 150];
const DIFFICULTY_OPTS = [
  "Any difficulty",
  "Brutal+",
  "Brutal+ 1–3",
  "Brutal+ 4–6",
  "Brutal",
  "Hard",
  "Normal",
  "Casual",
  "Mutation",
  "Custom mutation",
];

// [option, region code of the replay]. The Asia server covers Korea and Taiwan.
const REGION_OPTS = [
  ["All regions", ""],
  ["China server", "CN"],
  ["Asia server", "KR"],
  ["Europe server", "EU"],
  ["Americas server", "NA"],
];

const COMMANDER_ART = {
  "Han & Horner": "Horner",
  "Han and Horner": "Horner",
};

const i18n = new I18n();
const urlParams = new URLSearchParams(location.search);
let maskNames = urlParams.get("mask_names") === "1";
let statsCtrl = null;
let weekliesCtrl = null;
let playersCtrl = null;
let settingsCtrl = null;
let linksCtrl = null;
let telemetryCtrl = null;
let updateCtrl = null;
let feedbackCtrl = null;
let guideCtrl = null;

const state = {
  games: [],
  filtered: [],
  counts: { games_local: 0, games_total: 0, maps: 0, weeklies_done: 0, weeklies_total: 180, players: 0 },
  selectedHash: null,
  resultFilter: "all",
  difficultyFilter: "Any difficulty",
  regionFilter: "",
  searchText: "",
  showArchived: false,
  fontPercent: 100,
  settings: {},
  overlayVisible: false,
  overlayHash: null,
  overlayClickThrough: true,
  overlayOpacity: 0.85,
  activePage: "games",
};

window.__cxlPerf = {
  navStart: performance.timeOrigin,
  domReadyMs: Math.round(performance.now()),
  gamesLoadedMs: null,
  firstFrameMs: null,
};

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
}

function esc(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function displayPlayerName(player, slotIndex) {
  if (maskNames) {
    if (i18n.lang === "zh") return slotIndex === 0 ? "测试玩家一" : "测试玩家二";
    return slotIndex === 0 ? "Player 1" : "Player 2";
  }
  return (player && player.name) || "—";
}

function artName(commander) {
  if (!commander) return "";
  return COMMANDER_ART[commander] || commander;
}

function killShareInfo(g) {
  const k1 = g?.p1?.kills;
  const k2 = g?.p2?.kills;
  if (k1 != null && k2 != null) {
    const total = k1 + k2;
    if (total > 0) {
      const first = Math.round((100 * k1) / total);
      const second = 100 - first;
      return {
        hasShare: true,
        w1: first,
        w2: second,
        p1Text: `${first}%`,
        p2Text: `${second}%`,
        tooltip: `${i18n.killsText(k1)} / ${i18n.killsText(k2)}`,
        note: "",
      };
    }
    const zeroMsg = i18n.tr("Both players had 0 kills; no kill share");
    return {
      hasShare: false,
      w1: 0,
      w2: 0,
      p1Text: "—",
      p2Text: "—",
      tooltip: zeroMsg,
      note: zeroMsg,
    };
  }
  const hasFile = !g?.archived && g?.has_local_file !== false && !!g?.file;
  const missingMsg = hasFile
    ? i18n.tr(
        state.settings?.auto_backfill_kills !== false
          ? "Analyzing replay to fill kill data…"
          : "Not yet fully analyzed (select or enable auto-fill)"
      )
    : i18n.tr("No replay file; kill data unavailable");
  return {
    hasShare: false,
    w1: 0,
    w2: 0,
    p1Text: "—",
    p2Text: "—",
    tooltip: missingMsg,
    note: missingMsg,
  };
}

function splitDate(raw) {
  if (!raw) return ["—", ""];
  const clean = String(raw).replace(/:/g, "-");
  return [clean.slice(5, 10), raw.slice(11, 16)];
}

function fullDate(raw) {
  if (!raw) return "—";
  return `${raw.slice(0, 10).replace(/:/g, "-")} ${raw.slice(11, 16)}`;
}

function matchesDifficulty(g, sel) {
  if (sel === "Any difficulty") return true;
  if (sel === "Mutation") return !!g.weekly;
  if (sel === "Custom mutation") return !!(g.extension && !g.weekly);
  const lvl = g.plus_level;
  if (sel === "Brutal+") return lvl !== 0;
  if (sel === "Brutal+ 1–3") return lvl >= 1 && lvl <= 3;
  if (sel === "Brutal+ 4–6") return lvl >= 4 && lvl <= 6;
  return lvl === 0 && Array.isArray(g.difficulty) && g.difficulty.includes(sel);
}

function matchesSearch(g, q) {
  if (!q) return true;
  const hay = [
    g.map_name,
    i18n.mapName(g.map_name),
    g.p1?.commander,
    i18n.term(g.p1?.commander),
    g.p2?.commander,
    i18n.term(g.p2?.commander),
    g.p1?.name,
    g.p2?.name,
    g.weekly_title,
    i18n.weeklyTitle(g.weekly_title),
    ...(g.mutators || []),
    ...(g.mutators || []).map((m) => i18n.mutatorName(m)),
    g.date, fullDate(g.date),
    i18n.difficultyLabel(g), g.ext_difficulty,
    g.plus_level > 0 ? "Brutal+ " + g.plus_level : g.plus_level === null ? "Brutal+" : "",
    g.result, i18n.tr(g.result),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return q
    .split(/\s+/)
    .filter(Boolean)
    .every((tok) => hay.includes(tok));
}

function applyColors(p1, p2) {
  const valid = /^#[0-9a-f]{6}$/i;
  document.documentElement.style.setProperty("--p1", valid.test(p1) ? p1 : "#00BB00");
  document.documentElement.style.setProperty("--p2", valid.test(p2) ? p2 : "#FFFF00");
}

function applyTheme(isDark) {
  document.documentElement.style.backgroundColor = isDark === false ? "#f7f7f5" : "#17191d";
  document.body.classList.toggle("light-theme", isDark === false);
}

function applyFontScale(pct, persist = false) {
  const valid = FONT_STEPS.includes(pct) ? pct : 100;
  state.fontPercent = valid;
  document.documentElement.style.setProperty("--scale", String(valid / 100));
  document.getElementById("font-reset").textContent = `${valid}%`;
  if (persist) {
    saveSettingsPatch({ ui_font_percent: valid });
  }
}

function populateDifficultyDropdown() {
  const sel = document.getElementById("difficulty-select");
  const prev = state.difficultyFilter;
  sel.innerHTML = "";
  for (const key of DIFFICULTY_OPTS) {
    const opt = document.createElement("option");
    opt.value = key;
    opt.textContent = i18n.tr(key);
    sel.appendChild(opt);
  }
  sel.value = prev;
}

function populateRegionDropdown() {
  const sel = document.getElementById("region-select");
  sel.innerHTML = "";
  for (const [label, code] of REGION_OPTS) {
    const opt = document.createElement("option");
    opt.value = code;
    opt.textContent = i18n.tr(label);
    sel.appendChild(opt);
  }
  sel.value = state.regionFilter;
  sel.setAttribute("aria-label", i18n.tr("Region"));
}

function translateStaticUI() {
  document.querySelectorAll("[data-tr]").forEach((el) => {
    const key = el.dataset.tr;
    el.textContent = i18n.tr(key);
  });
  document.getElementById("search-box").placeholder = i18n.tr("Search placeholder");
  document.getElementById("lang-en").classList.toggle("active", i18n.lang === "en");
  document.getElementById("lang-zh").classList.toggle("active", i18n.lang === "zh");
  document.getElementById("footer-version").textContent = `${i18n.tr("Version")} ${VERSION}`;
  updateCtrl?.render();
  feedbackCtrl?.render();
  populateDifficultyDropdown();
  populateRegionDropdown();
  updateOverlayActionButtons();
  if (lastBackfillState) updateBackfillBar(lastBackfillState);
  if (statsCtrl) statsCtrl.retranslate();
  if (weekliesCtrl) weekliesCtrl.onLanguageChanged();
  if (playersCtrl) playersCtrl.onLanguageChanged();
  if (settingsCtrl) settingsCtrl.onLanguageChanged();
  if (linksCtrl) linksCtrl.onLanguageChanged();
  telemetryCtrl?.renderStatus();
}

function updateOverlayActionButtons() {
  const btnToggle = document.getElementById("btn-toggle-overlay");
  const isShowingSelected = state.overlayVisible && state.overlayHash === state.selectedHash;
  btnToggle.textContent = i18n.tr(isShowingSelected ? "Hide overlay" : "Show overlay");
  const btnMode = document.getElementById("btn-overlay-mode");
  btnMode.textContent = i18n.tr(state.overlayClickThrough ? "Click-through" : "Interactive");
  const chk = document.getElementById("set-click-through");
  if (chk) chk.checked = state.overlayClickThrough;
  const rng = document.getElementById("set-opacity");
  const pct = Math.round(state.overlayOpacity * 100);
  if (rng) rng.value = String(pct);
  const val = document.getElementById("set-opacity-val");
  if (val) val.textContent = `${pct}%`;
}

function matchesFilters(g, q) {
  return (state.showArchived || !g.archived)
    && (state.resultFilter === "all" || g.result === state.resultFilter)
    && matchesDifficulty(g, state.difficultyFilter)
    && (!state.regionFilter || g.region === state.regionFilter)
    && matchesSearch(g, q);
}

function updateShownCount() {
  document.getElementById("shown-count").textContent = i18n.shownText(
    state.filtered.length,
    state.counts.games_total || state.games.length
  );
}

function refilterAndRender(reportSelection = true) {
  const q = state.searchText.trim().toLowerCase();
  state.filtered = state.games.filter(g => matchesFilters(g, q));
  updateShownCount();
  if (!state.filtered.some((g) => g.hash === state.selectedHash)) {
    state.selectedHash = state.filtered[0]?.hash || null;
  }
  renderGamesList();
  renderDetailPanel();
  if (reportSelection && state.selectedHash) {
    invoke("set_selected_replay", { hash: state.selectedHash }).catch(() => {});
  }
}

function subtitleForGame(g) {
  const parts = [i18n.tr(g.result)];
  parts.push(i18n.difficultyLabel(g));
  if (g.weekly && g.weekly_title) {
    parts.push(i18n.weeklyTitle(g.weekly_title));
  } else if (g.mutators && g.mutators.length) {
    parts.push(g.mutators.map((m) => i18n.mutatorName(m)).join(" · "));
  }
  return parts.filter(Boolean).join(" · ");
}

function renderGamesList() {
  const host = document.getElementById("games-list");
  if (!state.filtered.length) {
    host.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`;
    return;
  }

  const frag = document.createDocumentFragment();
  for (const g of state.filtered) frag.appendChild(createGameRow(g));
  host.replaceChildren(frag);
}

function createGameRow(g) {
    const row = document.createElement("div");
    row.className = "game-row" + (g.hash === state.selectedHash ? " selected" : "");
    row.dataset.hash = g.hash;

    const [day, clock] = splitDate(g.date);
    const ks = killShareInfo(g);
    const cmdLine = `${i18n.term(g.p1?.commander || "—")} + ${i18n.term(g.p2?.commander || "—")}`;
    const nameLine = `${displayPlayerName(g.p1, 0)} · ${displayPlayerName(g.p2, 1)}`;
    const isDefeat = g.result === "Defeat";

    row.innerHTML = `
      <div class="cell-date num"><span class="d-day">${esc(day)}</span><span class="d-time">${esc(clock)}</span></div>
      <div class="cell-map">
        <div class="m-name">${esc(i18n.mapName(g.map_name))}</div>
        <div class="m-sub ${isDefeat ? "defeat" : "victory"}">${esc(subtitleForGame(g))}</div>
      </div>
      <div class="cell-players">
        <div class="p-cmd">${esc(cmdLine)}</div>
        <div class="p-names">${esc(nameLine)}</div>
      </div>
      <div class="cell-share" title="${esc(ks.tooltip)}">
        <div class="mini-bar"><div class="b1" style="width:${ks.w1}%"></div><div class="b2" style="width:${ks.w2}%"></div></div>
        <div class="share-nums num"><span>${ks.p1Text}</span><span>${ks.p2Text}</span></div>
      </div>
      <div class="cell-len num">${esc(g.form_alength || "—")}</div>
    `;
    return row;
}

// Listen before requesting a snapshot. Backfill can finish while get_games is in flight.
let pendingUpdates = [];
let importsChanged = false;
let snapshotGeneration = 0;

function mergeReplay(p, insert) {
  const g = p.replay;
  if (p.prev_hash && p.prev_hash !== g.hash) {
    if (state.selectedHash === p.prev_hash) state.selectedHash = g.hash;
    if (state.overlayHash === p.prev_hash) state.overlayHash = g.hash;
    if (state.games.some(row => row.hash === p.prev_hash)) {
      state.games = state.games.filter(row => row.hash !== g.hash);
    }
  }
  const idx = state.games.findIndex(row => row.hash === g.hash || row.hash === p.prev_hash);
  if (idx >= 0) state.games[idx] = g;
  else if (insert) insert(state.games);
  if (p.counts) state.counts = p.counts;
}

function applySnapshot(res, reportSelection = true) {
  state.games = res.games || [];
  state.counts = res.counts || state.counts;
  for (const p of pendingUpdates) {
    if (p.startup_import) importStartupGame(p);
    else mergeReplay(p, list => list.unshift(p.replay));
  }
  pendingUpdates = null;
  state.gamesReady = true;
  updateNavBadges();
  refilterAndRender(reportSelection);
}

async function refreshAccountFolder({ folderChanged = true } = {}) {
  const generation = ++snapshotGeneration;
  pendingUpdates = [];
  lastBackfillState = null;
  try {
    const res = await invoke("sidecar_get_games");
    if (generation !== snapshotGeneration) return;
    applySnapshot(res, folderChanged);
    updateBackfillBar(lastBackfillState || res.backfill);
    for (const ctrl of [statsCtrl, weekliesCtrl]) {
      if (ctrl?.loaded) ctrl.refresh();
    }
    if (playersCtrl?.loaded) await playersCtrl.refresh();
    if (folderChanged) {
      showToast(i18n.lang === "zh" ? "账号目录已更新，录像监控已切换" : "Account folder updated. Replay monitoring switched.");
    }
  } catch (e) {
    if (generation !== snapshotGeneration) return;
    pendingUpdates = null;
    showToast(String(e));
  }
}
function importStartupGame(p) {
  const g = p.replay;
  const matches = row => row.hash === g.hash || row.hash === p.prev_hash;
  function insert(list) {
    const idx = list.findIndex(row => row.date < g.date);
    const position = idx < 0 ? list.length : idx;
    list.splice(position, 0, g);
    return position;
  }
  mergeReplay(p, insert);
  importsChanged = true;
  if (pendingUpdates) return;
  updateNavBadges();
  if (state.filtered.some(matches) || !state.selectedHash) {
    refilterAndRender(!state.selectedHash);
    return;
  }
  // Insert just the new row. Preserve the current game's scroll and selection.
  if (matchesFilters(g, state.searchText.trim().toLowerCase())) {
    const host = document.getElementById("games-list");
    const index = insert(state.filtered);
    host.insertBefore(createGameRow(g), host.children[index] || null);
  }
  updateShownCount();
}

function updateGameRowInPlace(replay, prevHash) {
  if (!replay || !replay.hash) return;
  const matchHash = (h) => h === replay.hash || (prevHash && h === prevHash);
  mergeReplay({ replay, prev_hash: prevHash });
  if (prevHash && prevHash !== replay.hash) {
    refilterAndRender(false);
    return;
  }
  const fIdx = state.filtered.findIndex((g) => matchHash(g.hash));
  if (fIdx >= 0) state.filtered[fIdx] = replay;

  const rowEl = document.querySelector(`.game-row[data-hash="${CSS.escape(replay.hash)}"]`);
  if (rowEl) {
    const ks = killShareInfo(replay);
    const shareCell = rowEl.querySelector(".cell-share");
    if (shareCell) {
      shareCell.title = ks.tooltip;
      const b1 = shareCell.querySelector(".mini-bar .b1");
      const b2 = shareCell.querySelector(".mini-bar .b2");
      if (b1) b1.style.width = `${ks.w1}%`;
      if (b2) b2.style.width = `${ks.w2}%`;
      const spans = shareCell.querySelectorAll(".share-nums span");
      if (spans[0]) spans[0].textContent = ks.p1Text;
      if (spans[1]) spans[1].textContent = ks.p2Text;
    }
    const lenEl = rowEl.querySelector(".cell-len");
    if (lenEl && replay.form_alength) lenEl.textContent = replay.form_alength;
  }

  if (matchHash(state.selectedHash)) {
    state.selectedHash = replay.hash;
    updateAllyInfoButton(replay);
    updateDetailKillShareInPlace(replay);
  }
}

function updateDetailKillShareInPlace(g) {
  const sec = document.getElementById("detail-kill-section");
  if (!sec || !g) return;
  const ks = killShareInfo(g);
  sec.title = ks.tooltip;
  const b1 = sec.querySelector(".detail-bar .b1");
  const b2 = sec.querySelector(".detail-bar .b2");
  if (b1) b1.style.width = `${ks.w1}%`;
  if (b2) b2.style.width = `${ks.w2}%`;
  const pct1 = sec.querySelector(".dp-col:not(.right) .dp-pct");
  const pct2 = sec.querySelector(".dp-col.right .dp-pct");
  const k1 = sec.querySelector(".dp-col:not(.right) .dp-kills");
  const k2 = sec.querySelector(".dp-col.right .dp-kills");
  if (pct1) pct1.textContent = ks.p1Text;
  if (pct2) pct2.textContent = ks.p2Text;
  if (k1) k1.textContent = i18n.killsText(g.p1?.kills);
  if (k2) k2.textContent = i18n.killsText(g.p2?.kills);
  const noteEl = sec.querySelector(".kill-note");
  if (noteEl) {
    noteEl.textContent = ks.note;
    noteEl.style.display = ks.note ? "" : "none";
  }
}

let lastBackfillState = null;
function updateBackfillBar(st) {
  lastBackfillState = st;
  const bar = document.getElementById("backfill-bar");
  const txt = document.getElementById("backfill-bar-text");
  if (!bar || !txt) return;
  if (st?.startup_scanning && !st.startup_remaining) {
    const zh = i18n.lang === "zh";
    const label = st.paused_in_match
      ? (zh ? "对局进行中，已暂停检查录像" : "Match in progress, scan paused")
      : (zh ? "正在检查录像文件夹…" : "Checking replay folder…");
    txt.textContent = label + " (" + st.scan_done + " / " + st.scan_total + ")";
    bar.style.display = "flex";
    bar.classList.toggle("paused", !!st.paused_in_match);
    return;
  }
  if (st?.startup_remaining > 0) {
    const zh = i18n.lang === "zh";
    const label = st.paused_in_match
      ? (zh ? "对局进行中，已暂停补录" : "Match in progress, import paused")
      : (zh ? "正在补录" : "Importing");
    const progress = `${st.startup_done || 0} / ${st.startup_total}`;
    txt.textContent = zh ? `${label} ${st.startup_total} 局新录像（${progress}）`
      : `${label} new replays (${progress})`;
    bar.style.display = "flex";
    bar.classList.toggle("paused", !!st.paused_in_match);
    return;
  }
  if (importsChanged && !pendingUpdates && st?.startup_remaining === 0) {
    importsChanged = false;
    for (const ctrl of [statsCtrl, weekliesCtrl, playersCtrl]) {
      if (ctrl?.loaded) ctrl.refresh();
    }
  }
  if (!st || (!st.running && !st.paused_in_match) || (st.remaining || 0) <= 0) {
    bar.style.display = "none";
    bar.classList.remove("paused");
    return;
  }
  const done = Number(st.done || 0);
  const total = Math.max(done + Number(st.remaining || 0), Number(st.total || 0));
  bar.style.display = "flex";
  bar.classList.toggle("paused", !!st.paused_in_match);
  if (st.paused_in_match) {
    txt.textContent =
      i18n.lang === "zh"
        ? `对局进行中，已暂停补全击杀和队友数据 (${done} / ${total})`
        : `Match in progress — paused kills and ally stats (${done} / ${total})`;
  } else {
    txt.textContent =
      i18n.lang === "zh"
        ? `正在补全击杀和队友数据 ${done} / ${total}`
        : `Filling kills and ally stats ${done} / ${total}`;
  }
}

function selectGame(hash) {
  if (!hash) return;
  if (state.selectedHash === hash) {
    // The automatic post-game overlay can show a game hidden by the list filter.
    if (state.overlayHash !== hash) {
      invoke("set_selected_replay", { hash }).catch(() => {});
      if (state.overlayVisible) invoke("switch_overlay_replay", { hash }).catch(() => {});
    }
    return;
  }
  const prevEl = document.querySelector(`.game-row[data-hash="${CSS.escape(state.selectedHash || "")}"]`);
  if (prevEl) prevEl.classList.remove("selected");
  state.selectedHash = hash;
  const nextEl = document.querySelector(`.game-row[data-hash="${CSS.escape(hash)}"]`);
  if (nextEl) nextEl.classList.add("selected");
  invoke("set_selected_replay", { hash }).catch(() => {});
  if (state.overlayVisible) {
    invoke("switch_overlay_replay", { hash }).catch(() => {});
  }
  renderDetailPanel();
  updateOverlayActionButtons();
}

function renderMasteryBlock(player, slotIndex) {
  const cmd = i18n.term(player?.commander || "—");
  const prestige = i18n.term(player?.prestige_name || "") || displayPlayerName(player, slotIndex);
  const vals = Array.isArray(player?.masteries) ? player.masteries : [];
  const names = Array.isArray(player?.mastery_names) ? player.mastery_names : [];
  const summary =
    vals.length === 6
      ? `${vals[0]} / ${vals[1]}   ${vals[2]} / ${vals[3]}   ${vals[4]} / ${vals[5]}`
      : "—";
  const items = vals
    .map(
      (v, idx) =>
        `<li><span class="mp num">${esc(v)}</span><span>${esc(i18n.term(names[idx] || `#${idx + 1}`))}</span></li>`
    )
    .join("");
  return `
    <div class="mastery-block">
      <div class="mastery-head">${esc(cmd)} · ${esc(prestige)}</div>
      <div class="mastery-vals num">${esc(summary)}</div>
      ${
        items
          ? `<details class="mastery-details"><summary>${esc(i18n.tr("Power sets"))}</summary><ul>${items}</ul></details>`
          : ""
      }
    </div>
  `;
}

const ALLY_INFO_REASONS = {
  no_selection: "Select a game to view ally info.",
  both_local: "Both players are local accounts.",
  neither_local: "Neither player is a local account.",
  not_coop: "This is not a two-player co-op game.",
  unavailable: "Ally info is unavailable for this game.",
};

function updateAllyInfoButton(game) {
  const reason = game?.hash ? game.ally_info_reason ?? "unavailable" : "no_selection";
  const button = document.getElementById("btn-ally-info");
  const tip = document.getElementById("ally-info-tip");
  button.disabled = reason !== "";
  button.parentElement.tabIndex = button.disabled ? 0 : -1;
  tip.dataset.tr = button.disabled ? ALLY_INFO_REASONS[reason] || ALLY_INFO_REASONS.unavailable : "";
  tip.textContent = i18n.tr(tip.dataset.tr);
}

async function showSelectedAllyInfo() {
  const hash = state.selectedHash;
  if (!hash || document.getElementById("btn-ally-info").disabled) return;
  try {
    await invoke("show_replay_ally_summary", { hash });
  } catch (error) {
    showToast(i18n.tr(ALLY_INFO_REASONS[String(error)] || "Could not display ally info."));
  }
}

function renderDetailPanel() {
  const body = document.getElementById("detail-scroll");
  const g = state.games.find((x) => x.hash === state.selectedHash);
  updateAllyInfoButton(g);
  const btnFind = document.getElementById("btn-find-file");
  if (!g) {
    body.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`;
    btnFind.disabled = true;
    return;
  }

  btnFind.disabled = !!g.archived || !g.file;

  const isDefeat = g.result === "Defeat";
  const ks = killShareInfo(g);
  const p1Art = artName(g.p1?.commander);
  const p2Art = artName(g.p2?.commander);
  const mapImgSrc = `assets/maps/${encodeURIComponent(g.map_name)}.jpg`;

  let factorsHtml = "";
  const muts = g.mutators || [];
  if (muts.length || g.brutal_plus) {
    const fbIcon = i18n.mutatorFallbackIconUrl();
    const rows = muts
      .map((id) => {
        const name = i18n.mutatorName(id);
        const desc = i18n.mutatorDesc(id);
        const icon = i18n.mutatorIconUrl(id);
        return `<div class="factor-item" data-mutator-id="${esc(id)}" title="${esc(desc)}"><img src="${icon}" alt="" onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src='${fbIcon}';}"><span>${esc(name)}</span></div>`;
      })
      .join("");
    const statusLabel = i18n.factorStatusLabel(g.factor_status);
    const statusLine =
      statusLabel || g.factor_note
        ? `<div class="factor-status-note">${statusLabel ? `<span class="factor-badge">${esc(statusLabel)}</span>` : ""}${esc(
            i18n.lang === "zh" ? g.factor_note || "" : ""
          )}</div>`
        : "";
    factorsHtml = `
      <div class="detail-section">
        <div class="detail-section-title">${esc(i18n.tr("Mutators"))}</div>
        ${rows || `<div class="field-hint">${esc(i18n.tr("No verified mutators"))}</div>`}
        ${statusLine}
      </div>
    `;
  }

  const extraCopies = Math.max(0, (g.media_count || 0) - 1);
  const sourceBanner =
    g.archived || g.verified_copy
      ? `<div class="detail-section"><div class="field-hint">${esc(
          i18n.tr(g.archived ? "History · replay file unavailable" : "History · verified replay copy")
        )}</div></div>`
      : "";

  body.innerHTML = `
    <div class="detail-banner">
      <img class="banner-map" src="${mapImgSrc}" alt="" onerror="this.style.display='none'" />
      ${p1Art ? `<img class="banner-portrait left" src="assets/Commanders/${encodeURIComponent(p1Art)}.png" alt="" onerror="this.style.display='none'" />` : ""}
      ${p2Art ? `<img class="banner-portrait right" src="assets/Commanders/${encodeURIComponent(p2Art)}.png" alt="" onerror="this.style.display='none'" />` : ""}
      <div class="banner-vignette"></div>
      <div class="banner-overlay">
        <div class="banner-result ${isDefeat ? "defeat" : ""}">${esc(i18n.tr(g.result))}</div>
        <div class="banner-sub num">${esc(i18n.mapName(g.map_name))} · ${esc(g.form_alength || "—")} · ${esc(i18n.difficultyLabel(g))}</div>
      </div>
    </div>
    ${g.weekly_title ? `<div class="detail-section"><strong>${esc(i18n.weeklyTitle(g.weekly_title))}</strong></div>` : ""}
    ${sourceBanner}
    <div class="detail-section" id="detail-kill-section" title="${esc(ks.tooltip)}">
      <div class="detail-section-title">${esc(i18n.tr("Kill share"))}</div>
      <div class="detail-bar"><div class="b1" style="width:${ks.w1}%"></div><div class="b2" style="width:${ks.w2}%"></div></div>
      <div class="detail-players">
        <div class="dp-col">
          <div class="dp-pct num p1-color">${ks.p1Text}</div>
          <div class="dp-name p1-color">${esc(displayPlayerName(g.p1, 0))} · ${esc(i18n.term(g.p1?.commander || "—"))}</div>
          <div class="dp-kills num">${esc(i18n.killsText(g.p1?.kills))}</div>
        </div>
        <div class="dp-col right">
          <div class="dp-pct num p2-color">${ks.p2Text}</div>
          <div class="dp-name p2-color">${esc(displayPlayerName(g.p2, 1))} · ${esc(i18n.term(g.p2?.commander || "—"))}</div>
          <div class="dp-kills num">${esc(i18n.killsText(g.p2?.kills))}</div>
        </div>
      </div>
      <div class="kill-note" style="${ks.note ? "" : "display:none"}">${esc(ks.note)}</div>
    </div>
    ${factorsHtml}
    <div class="detail-section">
      <div class="detail-section-title">${esc(i18n.tr("Replay"))}</div>
      <div class="meta-grid">
        <span class="meta-k">${esc(i18n.tr("Played"))}</span><span class="meta-v num">${esc(fullDate(g.date))}</span>
        <span class="meta-k">${esc(i18n.tr("Enemy"))}</span><span class="meta-v">${esc(i18n.enemyLabel(g))}</span>
        <span class="meta-k">${esc(i18n.tr("Difficulty"))}</span><span class="meta-v">${esc(i18n.difficultyLabel(g))}</span>
        <span class="meta-k">${esc(i18n.tr("Region"))}</span><span class="meta-v">${esc(g.region ? i18n.tr(g.region) : "—")}</span>
        <span class="meta-k">${esc(i18n.tr("Game version"))}</span><span class="meta-v num">${esc(g.game_version || "—")}</span>
      </div>
      ${extraCopies > 0 ? `<div class="field-hint" style="margin-top:6px">+ ${extraCopies} ${esc(i18n.tr("additional copies"))}</div>` : ""}
    </div>
    <div class="detail-section">
      <div class="detail-section-title">${esc(i18n.tr("Mastery"))}</div>
      ${renderMasteryBlock(g.p1, 0)}
      ${renderMasteryBlock(g.p2, 1)}
    </div>
  `;
  body.scrollTop = 0;
  updateOverlayActionButtons();
}

function updateNavBadges() {
  const c = state.counts || {};
  const set = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val == null ? "—" : String(val);
  };
  if (state.gamesReady) {
    set("badge-games", c.games_local ?? 0);
    set("badge-maps", c.maps ?? 0);
    set("badge-weeklies", `${c.weeklies_done ?? 0}/${c.weeklies_total ?? 180}`);
    set("badge-players", c.players ?? 0);
    set("ph-maps", c.maps ?? 0);
    set("ph-weeklies", `${c.weeklies_done ?? 0}/${c.weeklies_total ?? 180}`);
    set("ph-players", c.players ?? 0);
  }
}
function switchPage(pageId) {
  state.activePage = pageId;
  document.querySelectorAll(".nav-btn[data-page]").forEach((b) => {
    b.classList.toggle("active", b.dataset.page === pageId);
  });
  document.querySelectorAll(".page").forEach((p) => {
    p.classList.toggle("active", p.id === `page-${pageId}`);
  });
  if (pageId === "statistics" && statsCtrl) {
    statsCtrl.ensureLoaded();
  }
  if (pageId === "weeklies" && weekliesCtrl) {
    weekliesCtrl.ensureLoaded();
  }
  if (pageId === "players" && playersCtrl) {
    playersCtrl.ensureLoaded();
  }
  if (pageId === "settings" && settingsCtrl) {
    settingsCtrl.refreshHotkeyStatuses();
  }
  telemetryCtrl?.refresh();
}

async function saveSettingsPatch(patch) {
  try {
    const updated = await invoke("sidecar_save_settings", { patch });
    state.settings = updated;
    return updated;
  } catch (e) {
    if ("telemetry_asked" in patch) return null;
    if ("account_folder" in patch) throw e;
    showToast(String(e));
  }
}

async function toggleSelectedOverlay() {
  if (!state.selectedHash) return;
  try {
    const res = await invoke("show_replay_overlay", { hash: state.selectedHash });
    state.overlayVisible = !!res.visible;
    state.overlayHash = res.hash || state.selectedHash;
    updateOverlayActionButtons();
  } catch (e) {
    showToast(i18n.lang === "zh" ? `叠加层错误：${e}` : `Overlay error: ${e}`);
  }
}

async function captureOverlayScreenshot() {
  try {
    if (!state.overlayVisible && state.selectedHash) {
      await toggleSelectedOverlay();
      await new Promise((r) => setTimeout(r, 450));
    }
    const res = await invoke("overlay_screenshot_auto");
    const msg =
      i18n.lang === "zh"
        ? `叠加层透明截图已保存（${Math.round(res.bytes / 1024)} KB）：${res.path}`
        : `Overlay PNG saved (${Math.round(res.bytes / 1024)} KB): ${res.path}`;
    document.getElementById("set-shot-result").textContent = msg;
    showToast(msg);
  } catch (e) {
    showToast(i18n.lang === "zh" ? `截图失败：${e}` : `Screenshot failed: ${e}`);
  }
}

function applyLanguage(code) {
  state.settings.language = code;
  i18n.setLang(code);
  translateStaticUI();
  refilterAndRender();
}

let chosenLanguage;
function chooseLanguage(language) {
  chosenLanguage = language;
  applyLanguage(language);
  return saveSettingsPatch({ language, language_chosen: true });
}

function wireEvents() {
  document.querySelectorAll(".nav-btn[data-page]").forEach((btn) => {
    btn.addEventListener("click", () => switchPage(btn.dataset.page));
  });

  for (const language of ["en", "zh"]) {
    document.getElementById("lang-" + language).addEventListener("click", () => {
      chooseLanguage(language);
    });
  }

  document.getElementById("font-dec").addEventListener("click", () => {
    const idx = FONT_STEPS.indexOf(state.fontPercent);
    if (idx > 0) applyFontScale(FONT_STEPS[idx - 1], true);
  });
  document.getElementById("font-inc").addEventListener("click", () => {
    const idx = FONT_STEPS.indexOf(state.fontPercent);
    if (idx >= 0 && idx < FONT_STEPS.length - 1) applyFontScale(FONT_STEPS[idx + 1], true);
  });
  document.getElementById("font-reset").addEventListener("click", () => applyFontScale(100, true));

  window.addEventListener("keydown", (e) => {
    if (!e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "0") {
      e.preventDefault();
      applyFontScale(100, true);
    } else if (e.key === "-" || e.key === "_") {
      e.preventDefault();
      const idx = FONT_STEPS.indexOf(state.fontPercent);
      if (idx > 0) applyFontScale(FONT_STEPS[idx - 1], true);
    } else if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      const idx = FONT_STEPS.indexOf(state.fontPercent);
      if (idx >= 0 && idx < FONT_STEPS.length - 1) applyFontScale(FONT_STEPS[idx + 1], true);
    }
  });

  document.getElementById("search-box").addEventListener("input", (e) => {
    state.searchText = e.target.value;
    refilterAndRender();
  });

  document.querySelectorAll(".result-seg button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".result-seg button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.resultFilter = btn.dataset.res;
      refilterAndRender();
    });
  });

  document.getElementById("difficulty-select").addEventListener("change", (e) => {
    state.difficultyFilter = e.target.value;
    refilterAndRender();
  });

  document.getElementById("region-select").addEventListener("change", (e) => {
    state.regionFilter = e.target.value;
    refilterAndRender();
  });

  document.getElementById("show-archived").addEventListener("change", (e) => {
    state.showArchived = e.target.checked;
    refilterAndRender();
    saveSettingsPatch({ show_games_without_replay: state.showArchived });
  });

  const listEl = document.getElementById("games-list");
  listEl.addEventListener("click", (e) => {
    const row = e.target.closest(".game-row");
    if (row && row.dataset.hash) selectGame(row.dataset.hash);
  });
  listEl.addEventListener("dblclick", (e) => {
    const row = e.target.closest(".game-row");
    if (row && row.dataset.hash) {
      selectGame(row.dataset.hash);
      if (!state.overlayVisible) toggleSelectedOverlay();
    }
  });
  listEl.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const idx = state.filtered.findIndex((g) => g.hash === state.selectedHash);
    const next = idx + (e.key === "ArrowDown" ? 1 : -1);
    if (next >= 0 && next < state.filtered.length) {
      selectGame(state.filtered[next].hash);
      const row = document.querySelector(`.game-row[data-hash="${CSS.escape(state.filtered[next].hash)}"]`);
      if (row) row.scrollIntoView({ block: "nearest" });
    }
  });

  document.getElementById("btn-toggle-overlay").addEventListener("click", toggleSelectedOverlay);
  document.getElementById("btn-overlay-shot").addEventListener("click", captureOverlayScreenshot);

  document.getElementById("btn-overlay-mode").addEventListener("click", async () => {
    const next = !state.overlayClickThrough;
    state.overlayClickThrough = next;
    await invoke("overlay_set_click_through", { enabled: next }).catch(() => {});
    saveSettingsPatch({ overlay_click_through: next });
    updateOverlayActionButtons();
  });

  document.getElementById("btn-find-file").addEventListener("click", async () => {
    const g = state.games.find((x) => x.hash === state.selectedHash);
    if (!g || !g.file || g.archived) return;
    try {
      await invoke("reveal_in_explorer", { path: g.file });
    } catch (e) {
      showToast(String(e));
    }
  });

  document.getElementById("btn-game-chat").addEventListener("click", () => openChatModal());
  document.getElementById("btn-ally-info").addEventListener("click", showSelectedAllyInfo);
  document.getElementById("chat-modal-close").addEventListener("click", () => {
    document.getElementById("chat-modal")?.classList.remove("open");
  });

  // Delegated external link handler (covers sidebar, Links page, and About card)
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-url]");
    if (!a) return;
    e.preventDefault();
    invoke("open_external_url", { url: a.dataset.url }).catch(() => {});
  });

  listen("overlay:state", (ev) => {
    const p = ev.payload || {};
    state.overlayVisible = !!p.visible;
    state.overlayHash = p.hash || null;
    if (p.clickThrough != null) state.overlayClickThrough = !!p.clickThrough;
    if (p.opacity != null) state.overlayOpacity = Number(p.opacity);
    updateOverlayActionButtons();
  });

  listen("games:new_replay", (ev) => {
    const p = ev.payload || {};
    if (!p.replay?.hash) return; // Custom maps only display a post-game overlay.
    const selectNew = matchesFilters(p.replay, state.searchText.trim().toLowerCase());
    if (pendingUpdates) pendingUpdates.push(p);
    mergeReplay(p, list => list.unshift(p.replay));
    if (selectNew) state.selectedHash = p.replay.hash;
    const mapLabel = i18n.mapName(p.replay.map_name);
    const resLabel = i18n.tr(p.replay.result);
    showToast(
      i18n.lang === "zh"
        ? `新对局已解析：${mapLabel} · ${resLabel}`
        : `New replay parsed: ${mapLabel} · ${resLabel}`
    );
    if (p.counts) {
      state.counts = p.counts;
      state.gamesReady = true;
      updateNavBadges();
    }
    refilterAndRender(selectNew);
    if (statsCtrl && statsCtrl.loaded) {
      statsCtrl.refresh();
    }
    if (weekliesCtrl && weekliesCtrl.loaded) {
      weekliesCtrl.refresh();
    }
    if (playersCtrl && playersCtrl.loaded) {
      playersCtrl.refresh();
    }
  });

  listen("games:updated", (ev) => {
    const p = ev.payload || {};
    if (p.replay && p.replay.hash) {
      if (pendingUpdates) pendingUpdates.push(p);
      else if (p.startup_import) importStartupGame(p);
      else updateGameRowInPlace(p.replay, p.prev_hash || null);
    }
  });

  listen("games:backfill_progress", (ev) => {
    updateBackfillBar(ev.payload || {});
  });

  listen("stats:full_analysis_progress", (ev) => {
    if (statsCtrl) statsCtrl.onFullAnalysisProgress(ev.payload || {});
  });

  listen("stats:ally_index_updated", () => {
    if (state.activePage === "statistics") statsCtrl?.onAllyIndexUpdated();
  });

  // Expose helper for QA/screenshot masking without exposing user player names
  window.cxlSetMaskNames = (enabled) => {
    maskNames = !!enabled;
    renderGamesList();
    renderDetailPanel();
    if (statsCtrl && statsCtrl.data) {
      statsCtrl.renderHeader();
      statsCtrl.renderActivePane();
    }
    if (playersCtrl) {
      playersCtrl.onMaskChanged();
    }
    if (settingsCtrl) {
      settingsCtrl.syncFromSettings();
    }
  };
  window.cxlSwitchPage = switchPage;
  window.cxlSelectIndex = (idx) => {
    if (state.filtered[idx]) selectGame(state.filtered[idx].hash);
  };
  window.cxlSetLanguage = (code) => {
    i18n.setLang(code);
    translateStaticUI();
    refilterAndRender();
  };
  window.cxlSetFontPercent = (pct) => applyFontScale(pct, false);
  window.cxlSetTheme = (isDark) => applyTheme(isDark);
  window.cxlOpenChat = () => openChatModal();
}

async function openChatModal() {
  const hash = state.selectedHash;
  if (!hash) return;
  const modal = document.getElementById("chat-modal");
  const titleEl = document.getElementById("chat-modal-title");
  const bodyEl = document.getElementById("chat-modal-body");
  if (!modal || !bodyEl) return;
  modal.classList.add("open");
  bodyEl.innerHTML = `<div class="empty-state">${esc(i18n.tr("Loading replays…"))}</div>`;
  try {
    const res = await invoke("sidecar_get_game_chat", { hash });
    const mapLabel = res.map_name ? i18n.mapName(res.map_name) : "";
    if (titleEl) {
      titleEl.textContent = mapLabel ? `${i18n.tr("Chat log")} · ${mapLabel}` : i18n.tr("Chat log");
    }
    const msgs = res.messages || [];
    if (!msgs.length) {
      bodyEl.innerHTML = `<div class="empty-state">${esc(i18n.tr("No chat messages"))}</div>`;
      return;
    }
    bodyEl.innerHTML = `<div class="chat-list">${msgs
      .map((m) => {
        const slotIdx = m.player_slot === 1 ? 0 : 1;
        const sender = maskNames
          ? (i18n.lang === "zh" ? (slotIdx === 0 ? "测试玩家一" : "测试玩家二") : (slotIdx === 0 ? "Player 1" : "Player 2"))
          : (m.player_name || `P${m.player_slot}`);
        const colorCls = slotIdx === 0 ? "p1-color" : "p2-color";
        const msgText =
          i18n.lang === "zh" && String(m.text || "").trim() === "*has left the game*"
            ? i18n.tr("*has left the game*")
            : m.text;
        return `
          <div class="chat-item">
            <span class="chat-time num">${esc(i18n.formatDuration(m.time))}</span>
            <span class="chat-sender ${colorCls}">${esc(sender)}:</span>
            <span class="chat-text">${esc(msgText)}</span>
          </div>`;
      })
      .join("")}</div>`;
  } catch (e) {
    bodyEl.innerHTML = `<div class="empty-state">${esc(e)}</div>`;
  }
}

// Only retry the initial, read-only requests. Keep pendingUpdates intact until
// the first successful snapshot (or an explicit account-folder switch).
async function startupRequest(method) {
  const list = document.getElementById("games-list");
  let reported = "";
  const show = (text, failed) => {
    if (snapshotGeneration === 0 && !state.games.length) {
      list.innerHTML = `<div class="empty-state">${esc(text)}${failed
        ? `<p>${esc(i18n.tr("Startup error hint"))}</p><button type="button" class="btn" data-startup="logs">${esc(i18n.tr("Open log folder"))}</button>
          <button type="button" class="btn primary" data-startup="report" ${reported ? "disabled" : ""}>${esc(i18n.tr(reported || "Send error report"))}</button>` : ""}</div>`;
      if (failed) {
        list.querySelector("[data-startup=logs]")?.addEventListener("click", () => invoke("open_log_folder").catch(() => {}));
        list.querySelector("[data-startup=report]")?.addEventListener("click", async (event) => {
          const button = event.target;
          button.disabled = true;
          reported = "Sending…";
          button.textContent = i18n.tr(reported);
          const done = await invoke("send_error_report").then((r) => r?.ok === true, () => false);
          reported = done ? "Error report sent" : "";
          // The list is drawn again on every retry, so look the button up.
          const now = list.querySelector("[data-startup=report]");
          if (now) {
            now.disabled = done;
            now.textContent = i18n.tr(done ? "Error report sent" : "Could not send, retry");
          }
        });
      }
    }
  };
  const waiting = setTimeout(() => {
    show(i18n.lang === "zh" ? "正在启动后台引擎，请稍候…" : "Starting the background engine. Please wait…");
  }, 5000);
  while (snapshotGeneration === 0) {
    try {
      return await invoke(method);
    } catch (e) {
      show(i18n.lang === "zh" ? `后台引擎错误：${e} 将自动重试。` : `Sidecar error: ${e} Retrying automatically.`, true);
    } finally {
      clearTimeout(waiting);
    }
    await new Promise(resolve => setTimeout(resolve, 5000));
  }
  clearTimeout(waiting);
}

async function bootstrap() {
  statsCtrl = new StatisticsController({
    invoke,
    i18n,
    showToast,
    isMasked: () => maskNames,
    getSettings: () => state.settings,
    saveSettingsPatch,
    showOverlayByHash: async (hash) => {
      try {
        const res = await invoke("show_replay_overlay", { hash });
        state.overlayVisible = !!res.visible;
        state.overlayHash = res.hash || hash;
        updateOverlayActionButtons();
      } catch (e) {
        showToast(i18n.lang === "zh" ? `叠加层错误：${e}` : `Overlay error: ${e}`);
      }
    },
    showOverlayByFile: async (path) => {
      try {
        const res = await invoke("show_replay_file_overlay", { path });
        state.overlayVisible = !!res.visible;
        state.overlayHash = res.hash || null;
        updateOverlayActionButtons();
      } catch (e) {
        showToast(i18n.lang === "zh" ? `叠加层错误：${e}` : `Overlay error: ${e}`);
      }
    },
    revealFile: async (path) => {
      try {
        await invoke("reveal_in_explorer", { path });
      } catch (e) {
        showToast(String(e));
      }
    },
  });
  statsCtrl.init();
  weekliesCtrl = new WeekliesController({
    invoke,
    i18n,
    showToast,
    onCountsChanged: (done, total) => {
      const el = document.getElementById("badge-weeklies");
      if (el) el.textContent = `${done}/${total}`;
    },
    showOverlayByHash: async (hash) => {
      try {
        const res = await invoke("show_replay_overlay", { hash });
        state.overlayVisible = !!res.visible;
        state.overlayHash = res.hash || hash;
        updateOverlayActionButtons();
      } catch (e) {
        showToast(i18n.lang === "zh" ? `叠加层错误：${e}` : `Overlay error: ${e}`);
      }
    },
    showOverlayByFile: async (path) => {
      try {
        const res = await invoke("show_replay_file_overlay", { path });
        state.overlayVisible = !!res.visible;
        state.overlayHash = res.hash || null;
        updateOverlayActionButtons();
      } catch (e) {
        showToast(i18n.lang === "zh" ? `叠加层错误：${e}` : `Overlay error: ${e}`);
      }
    },
    revealFile: async (path) => {
      try {
        await invoke("reveal_in_explorer", { path });
      } catch (e) {
        showToast(String(e));
      }
    },
  });
  weekliesCtrl.init();
  playersCtrl = new PlayersController({
    invoke,
    i18n,
    showToast,
    isMasked: () => maskNames,
    getSettings: () => state.settings,
    canMarkOwn: () => pendingUpdates === null,
    saveSettingsPatch,
    onOwnHandlesChanged: () => refreshAccountFolder({ folderChanged: false }),
    onCountsChanged: (n) => {
      const el = document.getElementById("badge-players");
      if (el) el.textContent = String(n);
    },
  });
  playersCtrl.init();
  settingsCtrl = new SettingsController({
    invoke,
    listen,
    i18n,
    showToast,
    isMasked: () => maskNames,
    getSettings: () => state.settings,
    setSettings: (s) => {
      state.settings = s || {};
      // Reset restores the whole configuration. applyLanguage then refilters the list.
      state.showArchived = state.settings.show_games_without_replay === true;
      document.getElementById("show-archived").checked = state.showArchived;
    },
    saveSettingsPatch: async (patch) => {
      await saveSettingsPatch(patch);
      if (patch.overlay_opacity != null) state.overlayOpacity = Number(patch.overlay_opacity);
      if (patch.overlay_click_through != null) state.overlayClickThrough = !!patch.overlay_click_through;
      updateOverlayActionButtons();
    },
    applyLanguage,
    chooseLanguage,
    applyTheme,
    applyColors,
    applyFontScale,
    updateOverlayActionButtons,
    captureOverlayScreenshot,
    onAccountFolderChanged: () => refreshAccountFolder(),
  });
  settingsCtrl.init();
  telemetryCtrl = new TelemetryController({ invoke, listen, i18n, state, saveSettingsPatch });

  linksCtrl = new LinksController({
    invoke,
    i18n,
    showToast,
    onHotkeysReset: (statuses) => {
      if (settingsCtrl) {
        settingsCtrl.hotkeyStatuses = statuses || [];
        settingsCtrl._renderHotkeysRows();
      }
    },
  });
  linksCtrl.init();

  wireEvents();
  const initial = window.__cxlInitial || {};
  state.settings = { ...initial };
  try {
    await i18n.load();
    i18n.setLang(initial.language);
    applyFontScale(initial.ui_font_percent);
    state.showArchived = initial.show_games_without_replay === true;
    translateStaticUI();
  } finally {
    document.documentElement.removeAttribute("data-starting");
  }

  const languageReady = window.__cxlLanguageChoice?.then(chooseLanguage);
  const [info, cfg] = await Promise.all([
    invoke("app_info").catch(() => ({})),
    startupRequest("sidecar_get_settings"),
  ]);

  if (snapshotGeneration !== 0) return;
  // A choice made while the initial settings request was in flight wins.
  state.settings = chosenLanguage ? { ...cfg, language: chosenLanguage, language_chosen: true } : cfg;
  updateCtrl = new UpdateController({ invoke, listen, i18n, saveSettingsPatch, version: VERSION }, cfg.update_check !== false);
  feedbackCtrl = new FeedbackController({ invoke, listen, i18n });
  guideCtrl = new GuideController({
    invoke, i18n, state, saveSettingsPatch,
    openHotkeySettings: () => {
      switchPage("settings");
      document.getElementById("set-hotkeys-list")?.scrollIntoView({ block: "center" });
    },
  });
  i18n.setLang(state.settings.language);
  applyTheme(cfg.dark_theme !== false);
  applyFontScale(cfg.ui_font_percent || 100, false);
  applyColors(cfg.color_player1 || "#00BB00", cfg.color_player2 || "#FFFF00");
  state.showArchived = cfg.show_games_without_replay === true;
  state.overlayOpacity = Number(cfg.overlay_opacity || 0.85);
  state.overlayClickThrough = cfg.overlay_click_through !== false;

  document.getElementById("show-archived").checked = state.showArchived;
  settingsCtrl.setAppInfo(info, "");
  settingsCtrl.refreshHotkeyStatuses();
  linksCtrl.render();

  translateStaticUI();

  const res = await startupRequest("sidecar_get_games");
  if (snapshotGeneration !== 0) return;
  window.__cxlPerf.gamesLoadedMs = Math.round(performance.now());
  applySnapshot(res);
  if (playersCtrl.loaded) playersCtrl.render();
  if (res.account_folder && settingsCtrl) {
    settingsCtrl.setAppInfo(info, res.account_folder);
  }
  if (res.backfill || lastBackfillState) {
    updateBackfillBar(lastBackfillState || res.backfill);
  }
  window.cxlSelectHash = (h) => selectGame(h);
  requestAnimationFrame(() => {
    window.__cxlPerf.firstFrameMs = Math.round(performance.now());
    document.body.dataset.cxlReady = "1";
    invoke("mark_first_frame", {
      gamesCount: state.filtered.length,
      domMs: window.__cxlPerf.domReadyMs || 0,
      firstFrameMs: window.__cxlPerf.firstFrameMs || 0,
    }).catch(() => {});
    Promise.resolve(languageReady).then(() => telemetryCtrl.start());
    updateCtrl.start();
    feedbackCtrl.start();
    guideCtrl.start();
  });
}

bootstrap();
