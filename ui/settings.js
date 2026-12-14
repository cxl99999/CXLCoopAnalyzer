// P2-M5 Full Settings Page Controller — aligned 1:1 with v35 Round 31 defaults,
// live 6-hotkey keyboard recorder with instant global re-registration, dark/light theme,
// 7 individual chart toggles, overlay geometry/opacity/click-through, 4 colors, and native pickers.

const HOTKEY_ROWS = [
  { key: "hotkey_show/hide", label: "Show / Hide" },
  { key: "hotkey_show", label: "Show" },
  { key: "hotkey_hide", label: "Hide" },
  { key: "hotkey_newer", label: "Show newer replay" },
  { key: "hotkey_older", label: "Show older replay" },
  { key: "hotkey_winrates", label: "Show player info" },
];

const CHART_ITEMS = [
  { key: "army", label: "Army value" },
  { key: "supply", label: "Supply used" },
  { key: "kills", label: "Kill count" },
  { key: "collection_rate", label: "Collection rate" },
  { key: "minerals", label: "Minerals banked" },
  { key: "vespene", label: "Vespene banked" },
  { key: "resources", label: "Resources banked" },
];

const CODE_TO_KEY_LABEL = {
  Backslash: "\\",
  Slash: "/",
  Minus: "-",
  Equal: "=",
  BracketLeft: "[",
  BracketRight: "]",
  Semicolon: ";",
  Quote: "'",
  Comma: ",",
  Period: ".",
  Backquote: "`",
  Space: "Space",
  Tab: "Tab",
  Enter: "Enter",
  Insert: "Insert",
  Home: "Home",
  End: "End",
  PageUp: "PageUp",
  PageDown: "PageDown",
  ArrowUp: "Up",
  ArrowDown: "Down",
  ArrowLeft: "Left",
  ArrowRight: "Right",
  NumpadAdd: "NumpadAdd",
  NumpadSubtract: "NumpadSubtract",
  NumpadMultiply: "NumpadMultiply",
  NumpadDivide: "NumpadDivide",
  NumpadDecimal: "NumpadDecimal",
};

function keyEventToDisplayShortcut(ev) {
  const modCodes = new Set([
    "ControlLeft", "ControlRight", "ShiftLeft", "ShiftRight",
    "AltLeft", "AltRight", "MetaLeft", "MetaRight",
  ]);
  if (modCodes.has(ev.code)) return null;

  const mods = [];
  if (ev.ctrlKey) mods.push("Ctrl");
  if (ev.altKey) mods.push("Alt");
  if (ev.shiftKey) mods.push("Shift");
  if (ev.metaKey) mods.push("Win");

  let keyLabel = CODE_TO_KEY_LABEL[ev.code] || null;
  if (!keyLabel && /^Key([A-Z])$/.test(ev.code)) {
    keyLabel = ev.code.slice(3);
  } else if (!keyLabel && /^Digit([0-9])$/.test(ev.code)) {
    keyLabel = ev.code.slice(5);
  } else if (!keyLabel && /^F([1-9]|1[0-9]|2[0-4])$/.test(ev.code)) {
    keyLabel = ev.code;
  } else if (!keyLabel && /^Numpad([0-9])$/.test(ev.code)) {
    keyLabel = ev.code;
  }
  if (!keyLabel) return null;
  return [...mods, keyLabel].join("+");
}

function esc(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export class SettingsController {
  constructor(ctx) {
    // ctx: { invoke, listen, i18n, showToast, getSettings, setSettings, saveSettingsPatch,
    //        applyLanguage, applyTheme, applyColors, applyFontScale, updateOverlayActionButtons,
    //        captureOverlayScreenshot, onOverlayStateUpdate, onAccountFolderChanged }
    this.ctx = ctx;
    this.hotkeyStatuses = [];
    this.monitors = [];
    this.dataDir = "";
    this.accountFolderResolved = "";
    this.recordingAction = null;
  }

  init() {
    this._wireStaticHandlers();
    this._renderChartsGrid();
    this._renderHotkeysRows();

    if (this.ctx.listen) {
      this.ctx.listen("hotkeys:updated", (ev) => {
        if (Array.isArray(ev.payload)) {
          this.hotkeyStatuses = ev.payload;
          this._renderHotkeysRows();
        }
      });
    }

    window.cxlResetSettings = () => this.resetAllDefaults();
    window.cxlSetHotkey = (action, shortcut) => this._saveHotkey(action, shortcut);
    window.cxlGetHotkeyStatuses = () => this.hotkeyStatuses;
  }

  setAppInfo(info, accountFolderResolved) {
    this.monitors = (info && info.monitors) || [];
    this.dataDir = (info && info.data_dir) || "";
    if (accountFolderResolved) this.accountFolderResolved = accountFolderResolved;
    this._populateMonitors();
    const ddEl = document.getElementById("set-data-dir");
    if (ddEl) ddEl.textContent = this.dataDir || "—";
    this.syncFromSettings();
  }

  async refreshHotkeyStatuses() {
    try {
      this.hotkeyStatuses = await this.ctx.invoke("get_hotkey_statuses");
      this._renderHotkeysRows();
    } catch (e) {}
  }

  _populateMonitors() {
    const sel = document.getElementById("set-monitor");
    if (!sel) return;
    sel.innerHTML = "";
    for (const m of this.monitors) {
      const opt = document.createElement("option");
      opt.value = String(m.index);
      const prim = m.primary ? (this.ctx.i18n.lang === "zh" ? ", 主显示器" : ", Primary") : "";
      opt.textContent = `#${m.index} · ${m.width}×${m.height} (${m.scale_percent}%${prim})`;
      sel.appendChild(opt);
    }
    const cfg = this.ctx.getSettings() || {};
    sel.value = String(cfg.monitor || 1);
  }

  _populateTransitions() {
    const sel = document.getElementById("set-transitions");
    if (!sel) return;
    const { i18n } = this.ctx;
    const cur = (this.ctx.getSettings() || {}).overlay_transitions || "always";
    sel.innerHTML = [
      ["always", i18n.tr("Always on")],
      ["windows", i18n.tr("Follow Windows setting")],
      ["off", i18n.tr("Off")],
    ]
      .map(([val, label]) => `<option value="${val}">${esc(label)}</option>`)
      .join("");
    sel.value = cur;
  }

  syncFromSettings() {
    const cfg = this.ctx.getSettings() || {};
    const setChk = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.checked = !!val;
    };
    const setVal = (id, val) => {
      const el = document.getElementById(id);
      if (el && val != null) el.value = String(val);
    };

    // General
    setChk("set-start-windows", cfg.start_with_windows);
    setChk("set-start-minimized", cfg.start_minimized);
    setChk("set-min-tray", cfg.minimize_to_tray !== false);
    setChk("set-enable-logging", cfg.enable_logging !== false);
    setChk("set-dark-theme", cfg.dark_theme !== false);
    setChk("set-auto-backfill", cfg.auto_backfill_kills !== false);

    // Language
    setVal("set-language", cfg.language === "en" ? "en" : "zh");

    // Overlay
    setVal("set-duration", cfg.duration ?? 60);
    this._populateMonitors();
    setVal("set-monitor", cfg.monitor || 1);
    const opPct = Math.round(Number(cfg.overlay_opacity ?? 0.85) * 100);
    setVal("set-opacity", opPct);
    const opLbl = document.getElementById("set-opacity-val");
    if (opLbl) opLbl.textContent = `${opPct}%`;

    const scAuto = cfg.overlay_scale_auto !== false;
    const scPct = Math.max(70, Math.min(200, Math.round(Number(cfg.overlay_scale ?? 100) / 5) * 5));
    setChk("set-overlay-scale-auto", scAuto);
    setVal("set-overlay-scale", scAuto ? 100 : scPct);
    const scLbl = document.getElementById("set-overlay-scale-val");
    if (scLbl) {
      const autoWord = this.ctx.i18n.tr("Auto");
      scLbl.textContent = scAuto ? `${autoWord} (100%)` : `${scPct}%`;
    }

    const wPct = Math.round(Number(cfg.width ?? 0.72) * 100);
    setVal("set-width", wPct);
    const wLbl = document.getElementById("set-width-val");
    if (wLbl) wLbl.textContent = `${wPct}%`;

    setVal("set-right-offset", cfg.right_offset ?? 0);
    setVal("set-top-offset", cfg.top_offset ?? 0);
    this._populateTransitions();
    setChk("set-click-through", cfg.overlay_click_through !== false);
    setChk("set-show-session", cfg.show_session !== false);
    setChk("set-show-winrates", cfg.show_player_winrates !== false);
    setChk("set-hide-masteries", !!cfg.hide_overlay_masteries);
    setChk("set-show-mutator-details", !!cfg.show_mutator_details);
    setChk("set-force-hide", !!cfg.force_hide_overlay);

    // Charts
    setChk("set-show-charts", cfg.show_charts !== false);
    this._renderChartsGrid();

    // Hotkeys
    this._renderHotkeysRows();

    // Colors
    setVal("set-p1-color", cfg.color_player1 || "#00BB00");
    setVal("set-p2-color", cfg.color_player2 || "#FFFF00");
    setVal("set-amon-color", cfg.color_amon || "#FF4B3E");
    setVal("set-mastery-color", cfg.color_mastery || "#FFDC87");

    // Folders (anonymize personal Windows user/account paths when maskNames is active for screenshots)
    const masked = !!(this.ctx.isMasked && this.ctx.isMasked());
    const zh = this.ctx.i18n.lang === "zh";
    const accEl = document.getElementById("set-account-path");
    const accPath = cfg.account_folder || this.accountFolderResolved || "";
    if (accEl) {
      accEl.textContent = masked
        ? (zh ? "文档\\StarCraft II\\Accounts\\********" : "Documents\\StarCraft II\\Accounts\\********")
        : (accPath || (zh ? "自动检测" : "Auto-detected"));
      accEl.title = masked ? "" : accPath;
    }
    const ssEl = document.getElementById("set-screenshot-path");
    const ssPath = cfg.screenshot_folder || "";
    if (ssEl) {
      ssEl.textContent = masked ? (zh ? "桌面（默认）" : "Desktop (default)") : (ssPath || "—");
      ssEl.title = masked ? "" : ssPath;
    }
    const ddEl = document.getElementById("set-data-dir");
    if (ddEl) {
      ddEl.textContent = masked ? "%LOCALAPPDATA%\\CXLCoopAnalyzer" : (this.dataDir || "—");
    }
  }

  onLanguageChanged() {
    this._populateMonitors();
    this._populateTransitions();
    this._renderChartsGrid();
    this._renderHotkeysRows();
    this.syncFromSettings();
  }

  _renderChartsGrid() {
    const host = document.getElementById("set-charts-grid");
    if (!host) return;
    const { i18n } = this.ctx;
    const cfg = this.ctx.getSettings() || {};
    const charts = cfg.charts || {};
    const masterOn = cfg.show_charts !== false;

    host.innerHTML = CHART_ITEMS.map((item) => {
      const checked = !!charts[item.key];
      return `
        <label class="filter-chip ${masterOn ? "" : "dimmed"}">
          <input type="checkbox" data-chart-key="${item.key}" ${checked ? "checked" : ""} ${masterOn ? "" : "disabled"} />
          <span>${esc(i18n.tr(item.label))}</span>
        </label>`;
    }).join("");

    host.querySelectorAll("input[data-chart-key]").forEach((inp) => {
      inp.addEventListener("change", () => {
        const key = inp.dataset.chartKey;
        const cur = Object.assign({}, (this.ctx.getSettings() || {}).charts || {});
        cur[key] = inp.checked;
        this.ctx.saveSettingsPatch({ charts: cur });
      });
    });
  }

  _renderHotkeysRows() {
    const host = document.getElementById("set-hotkeys-list");
    if (!host) return;
    const { i18n } = this.ctx;
    const cfg = this.ctx.getSettings() || {};
    const statusMap = new Map((this.hotkeyStatuses || []).map((s) => [s.action, s]));

    host.innerHTML = HOTKEY_ROWS.map((row) => {
      const val = cfg[row.key];
      const st = statusMap.get(row.key);
      const isRec = this.recordingAction === row.key;
      const dispText = isRec
        ? i18n.tr("Press shortcut")
        : val
          ? val
          : i18n.tr("Not set");

      let badge = "";
      if (val && st) {
        if (st.registered) {
          const okTip = i18n.lang === "zh" ? `已注册：${val || st.display || ""}` : (st.tauri_spec || "");
          badge = `<span class="hk-status ok" title="${esc(okTip)}">✓</span>`;
        } else if (st.error === "duplicate") {
          badge = `<span class="hk-status err">${esc(i18n.lang === "zh" ? "冲突" : "Duplicate")}</span>`;
        } else if (st.error && st.error !== "disabled by env") {
          badge = `<span class="hk-status err" title="${esc(st.error)}">${esc(i18n.lang === "zh" ? "注册失败" : "Failed")}</span>`;
        }
      }

      return `
        <div class="hk-row">
          <button type="button" class="btn hk-trigger-btn" data-hk-trigger="${esc(row.key)}">${esc(i18n.tr(row.label))}</button>
          <button type="button" class="hk-recorder ${isRec ? "recording" : ""} ${val ? "" : "unset"}"
                  data-hk-record="${esc(row.key)}">${esc(dispText)}</button>
          <button type="button" class="btn hk-clear-btn" data-hk-clear="${esc(row.key)}" ${val ? "" : "disabled"}>${esc(i18n.tr("Clear"))}</button>
          ${badge}
        </div>`;
    }).join("");

    host.querySelectorAll("button[data-hk-trigger]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await this.ctx.invoke("trigger_hotkey_action", { action: btn.dataset.hkTrigger });
          if (res && res.reason) {
            const msg =
              i18n.lang === "zh" && res.reason === "No recent ally player winrate recorded yet"
                ? "尚未记录最近的盟友对局胜率"
                : res.reason;
            this.ctx.showToast(msg);
          }
        } catch (e) {
          this.ctx.showToast(String(e));
        }
      });
    });

    host.querySelectorAll("button[data-hk-record]").forEach((btn) => {
      const action = btn.dataset.hkRecord;
      btn.addEventListener("click", () => {
        this.recordingAction = this.recordingAction === action ? null : action;
        this._renderHotkeysRows();
        if (this.recordingAction === action) {
          const nextEl = host.querySelector(`button[data-hk-record="${CSS.escape(action)}"]`);
          if (nextEl) nextEl.focus();
        }
      });
      btn.addEventListener("keydown", async (ev) => {
        if (this.recordingAction !== action) return;
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.code === "Escape") {
          this.recordingAction = null;
          this._renderHotkeysRows();
          return;
        }
        if (ev.code === "Backspace" || ev.code === "Delete") {
          this.recordingAction = null;
          await this._saveHotkey(action, null);
          return;
        }
        const combo = keyEventToDisplayShortcut(ev);
        if (!combo) return;
        this.recordingAction = null;
        await this._saveHotkey(action, combo);
      });
      btn.addEventListener("blur", () => {
        if (this.recordingAction === action) {
          this.recordingAction = null;
          this._renderHotkeysRows();
        }
      });
    });

    host.querySelectorAll("button[data-hk-clear]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        this.recordingAction = null;
        await this._saveHotkey(btn.dataset.hkClear, null);
      });
    });
  }

  async _saveHotkey(action, shortcut) {
    const patch = {};
    patch[action] = shortcut;
    await this.ctx.saveSettingsPatch(patch);
    await this.refreshHotkeyStatuses();
  }

  async resetAllDefaults() {
    try {
      const res = await this.ctx.invoke("sidecar_reset_settings");
      if (res && res.settings) {
        this.ctx.setSettings(res.settings);
        this.hotkeyStatuses = res.hotkey_statuses || [];
        this.ctx.applyLanguage(res.settings.language || "zh");
        this.ctx.applyTheme(res.settings.dark_theme !== false);
        this.ctx.applyColors(
          res.settings.color_player1 || "#00BB00",
          res.settings.color_player2 || "#FFFF00"
        );
        this.ctx.applyFontScale(res.settings.ui_font_percent || 100, false);
        this.syncFromSettings();
        this.ctx.showToast(
          this.ctx.i18n.lang === "zh"
            ? "已恢复 v35 默认设置（Ctrl+\\，P1 #00BB00 / P2 #FFFF00）"
            : "Settings restored to v35 defaults (Ctrl+\\, P1 #00BB00 / P2 #FFFF00)"
        );
      }
    } catch (e) {
      this.ctx.showToast(String(e));
    }
  }

  _wireStaticHandlers() {
    const on = (id, ev, fn) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener(ev, fn);
    };

    on("set-btn-reset-all", "click", () => this.resetAllDefaults());

    // General
    on("set-start-windows", "change", async (e) => {
      try {
        const res = await this.ctx.invoke("set_start_with_windows", { enabled: e.target.checked });
        const cur = this.ctx.getSettings() || {};
        cur.start_with_windows = e.target.checked;
        const legacyDisabled = Array.isArray(res?.disabled_legacy) ? res.disabled_legacy.length : 0;
        this.ctx.showToast(
          this.ctx.i18n.lang === "zh"
            ? (e.target.checked
                ? (legacyDisabled ? `已启用随 Windows 启动（已停用 ${legacyDisabled} 个旧版自启项）` : "已启用随 Windows 启动")
                : "已关闭随 Windows 启动")
            : (e.target.checked
                ? (legacyDisabled ? `Start with Windows enabled (${legacyDisabled} legacy entry disabled)` : "Start with Windows enabled")
                : "Start with Windows disabled")
        );
      } catch (err) {
        this.ctx.showToast(String(err));
      }
    });
    on("set-start-minimized", "change", (e) => {
      this.ctx.saveSettingsPatch({ start_minimized: e.target.checked });
    });
    on("set-min-tray", "change", (e) => {
      this.ctx.saveSettingsPatch({ minimize_to_tray: e.target.checked });
    });
    on("set-enable-logging", "change", (e) => {
      this.ctx.saveSettingsPatch({ enable_logging: e.target.checked });
    });
    on("set-dark-theme", "change", (e) => {
      this.ctx.applyTheme(e.target.checked);
      this.ctx.saveSettingsPatch({ dark_theme: e.target.checked });
    });
    on("set-auto-backfill", "change", (e) => {
      this.ctx.saveSettingsPatch({ auto_backfill_kills: e.target.checked });
    });

    // Language
    on("set-language", "change", (e) => {
      this.ctx.applyLanguage(e.target.value);
      this.ctx.saveSettingsPatch({ language: e.target.value });
    });

    // Overlay
    on("set-duration", "change", (e) => {
      const val = Math.max(0, Math.min(600, parseInt(e.target.value, 10) || 0));
      e.target.value = String(val);
      this.ctx.saveSettingsPatch({ duration: val });
    });
    on("set-monitor", "change", (e) => {
      this.ctx.saveSettingsPatch({ monitor: Number(e.target.value) || 1 });
    });
    on("set-opacity", "input", (e) => {
      const val = Number(e.target.value) / 100;
      const lbl = document.getElementById("set-opacity-val");
      if (lbl) lbl.textContent = `${e.target.value}%`;
      this.ctx.invoke("overlay_set_opacity", { opacity: val }).catch(() => {});
    });
    on("set-opacity", "change", (e) => {
      const val = Number(e.target.value) / 100;
      this.ctx.saveSettingsPatch({ overlay_opacity: val });
    });
    on("set-overlay-scale-auto", "change", (e) => {
      const auto = e.target.checked;
      const rng = document.getElementById("set-overlay-scale");
      const lbl = document.getElementById("set-overlay-scale-val");
      const scale = auto ? 100 : Math.max(70, Math.min(200, Number(rng?.value || 100)));
      if (auto && rng) rng.value = "100";
      if (lbl) lbl.textContent = auto ? `${this.ctx.i18n.tr("Auto")} (100%)` : `${scale}%`;
      this.ctx.invoke("overlay_set_scale", { auto, scale }).catch(() => {});
      this.ctx.saveSettingsPatch({ overlay_scale_auto: auto, overlay_scale: scale });
    });
    on("set-overlay-scale", "input", (e) => {
      const scale = Math.max(70, Math.min(200, Math.round(Number(e.target.value) / 5) * 5));
      const chk = document.getElementById("set-overlay-scale-auto");
      const lbl = document.getElementById("set-overlay-scale-val");
      if (chk) chk.checked = false;
      if (lbl) lbl.textContent = `${scale}%`;
      this.ctx.invoke("overlay_set_scale", { auto: false, scale }).catch(() => {});
    });
    on("set-overlay-scale", "change", (e) => {
      const scale = Math.max(70, Math.min(200, Math.round(Number(e.target.value) / 5) * 5));
      this.ctx.saveSettingsPatch({ overlay_scale_auto: false, overlay_scale: scale });
    });
    on("set-width", "input", (e) => {
      const lbl = document.getElementById("set-width-val");
      if (lbl) lbl.textContent = `${e.target.value}%`;
    });
    on("set-width", "change", (e) => {
      const val = Math.max(0.45, Math.min(1.0, Number(e.target.value) / 100));
      this.ctx.saveSettingsPatch({ width: val });
    });
    on("set-right-offset", "change", (e) => {
      const val = Math.max(-2000, Math.min(2000, parseInt(e.target.value, 10) || 0));
      e.target.value = String(val);
      this.ctx.saveSettingsPatch({ right_offset: val });
    });
    on("set-top-offset", "change", (e) => {
      const val = Math.max(-2000, Math.min(2000, parseInt(e.target.value, 10) || 0));
      e.target.value = String(val);
      this.ctx.saveSettingsPatch({ top_offset: val });
    });
    on("set-transitions", "change", (e) => {
      this.ctx.saveSettingsPatch({ overlay_transitions: e.target.value });
    });
    on("set-click-through", "change", async (e) => {
      const enabled = e.target.checked;
      this.ctx.saveSettingsPatch({ overlay_click_through: enabled });
      this.ctx.invoke("overlay_set_click_through", { enabled }).catch(() => {});
    });
    on("set-show-session", "change", (e) => {
      this.ctx.saveSettingsPatch({ show_session: e.target.checked });
    });
    on("set-show-winrates", "change", (e) => {
      this.ctx.saveSettingsPatch({ show_player_winrates: e.target.checked });
    });
    on("set-hide-masteries", "change", (e) => {
      this.ctx.saveSettingsPatch({ hide_overlay_masteries: e.target.checked });
    });
    on("set-show-mutator-details", "change", (e) => {
      this.ctx.saveSettingsPatch({ show_mutator_details: e.target.checked });
    });
    on("set-force-hide", "change", (e) => {
      this.ctx.saveSettingsPatch({ force_hide_overlay: e.target.checked });
    });

    // Charts master
    on("set-show-charts", "change", async (e) => {
      await this.ctx.saveSettingsPatch({ show_charts: e.target.checked });
      this._renderChartsGrid();
    });

    // Colors
    const bindColor = (id, key) => {
      on(id, "change", (e) => {
        const val = e.target.value.toUpperCase();
        const patch = {};
        patch[key] = val;
        this.ctx.saveSettingsPatch(patch);
        const cfg = this.ctx.getSettings() || {};
        this.ctx.applyColors(
          key === "color_player1" ? val : (cfg.color_player1 || "#00BB00"),
          key === "color_player2" ? val : (cfg.color_player2 || "#FFFF00")
        );
      });
    };
    bindColor("set-p1-color", "color_player1");
    bindColor("set-p2-color", "color_player2");
    bindColor("set-amon-color", "color_amon");
    bindColor("set-mastery-color", "color_mastery");

    on("set-reset-colors", "click", async () => {
      await this.ctx.saveSettingsPatch({
        color_player1: "#00BB00",
        color_player2: "#FFFF00",
        color_amon: "#FF4B3E",
        color_mastery: "#FFDC87",
      });
      this.ctx.applyColors("#00BB00", "#FFFF00");
      this.syncFromSettings();
    });

    // Folders
    on("set-btn-account-folder", "click", async () => {
      try {
        const cur = (this.ctx.getSettings() || {}).account_folder || this.accountFolderResolved || "";
        const picked = await this.ctx.invoke("pick_folder", {
          title: this.ctx.i18n.tr("Account folder"),
          initialDir: cur || null,
        });
        if (picked) {
          await this.ctx.saveSettingsPatch({ account_folder: picked });
          this.accountFolderResolved = picked;
          this.syncFromSettings();
          if (this.ctx.onAccountFolderChanged) this.ctx.onAccountFolderChanged(picked);
        }
      } catch (e) {
        this.ctx.showToast(String(e));
      }
    });
    on("set-btn-copy-account", "click", () => {
      const txt = document.getElementById("set-account-path")?.title || "";
      if (txt && navigator.clipboard) {
        navigator.clipboard.writeText(txt).catch(() => {});
        this.ctx.showToast(this.ctx.i18n.lang === "zh" ? "已复制账号目录路径" : "Account path copied");
      }
    });

    on("set-btn-screenshot-folder", "click", async () => {
      try {
        const cur = (this.ctx.getSettings() || {}).screenshot_folder || "";
        const picked = await this.ctx.invoke("pick_folder", {
          title: this.ctx.i18n.tr("Screenshot folder"),
          initialDir: cur || null,
        });
        if (picked) {
          await this.ctx.saveSettingsPatch({ screenshot_folder: picked });
          this.syncFromSettings();
        }
      } catch (e) {
        this.ctx.showToast(String(e));
      }
    });
    on("set-btn-copy-screenshot", "click", () => {
      const txt = document.getElementById("set-screenshot-path")?.title || "";
      if (txt && navigator.clipboard) {
        navigator.clipboard.writeText(txt).catch(() => {});
        this.ctx.showToast(this.ctx.i18n.lang === "zh" ? "已复制截图目录路径" : "Screenshot path copied");
      }
    });

    on("set-btn-manual-parse", "click", async () => {
      try {
        const cur = (this.ctx.getSettings() || {}).account_folder || this.accountFolderResolved || "";
        const picked = await this.ctx.invoke("pick_replay_file", {
          title: this.ctx.i18n.tr("Parse replay"),
          initialDir: cur || null,
        });
        if (!picked) return;
        const res = await this.ctx.invoke("manual_parse_replay", { path: picked });
        const mapLabel = this.ctx.i18n.mapName(res.map_name || "");
        this.ctx.showToast(
          this.ctx.i18n.lang === "zh"
            ? `已解析并显示：${mapLabel}（JSON 已保存）`
            : `Parsed & displayed: ${mapLabel} (JSON saved)`
        );
      } catch (e) {
        this.ctx.showToast(String(e));
      }
    });

    on("set-btn-screenshot", "click", () => {
      if (this.ctx.captureOverlayScreenshot) this.ctx.captureOverlayScreenshot();
    });

    on("set-btn-desktop-shortcut", "click", async () => {
      try {
        const res = await this.ctx.invoke("create_desktop_shortcut", { destDir: null });
        this.ctx.showToast(
          this.ctx.i18n.lang === "zh"
            ? `桌面快捷方式已创建：${res.path}`
            : `Desktop shortcut created: ${res.path}`
        );
      } catch (e) {
        this.ctx.showToast(String(e));
      }
    });
  }
}
