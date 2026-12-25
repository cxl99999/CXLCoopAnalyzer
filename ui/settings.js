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

// Match the Windows virtual key used by global-hotkey. The physical code
// can describe a different letter on QWERTZ and AZERTY keyboards.
function shortcutCode(ev) {
  const vk = ev.keyCode;
  if (vk === 229) return "Process";
  if (vk >= 65 && vk <= 90) return "Key" + String.fromCharCode(vk);
  if (vk >= 48 && vk <= 57) return "Digit" + (vk - 48);
  if (vk >= 96 && vk <= 105) return "Numpad" + (vk - 96);
  if (vk >= 112 && vk <= 135) return "F" + (vk - 111);
  const virtualKeys = {
    8: "Backspace", 9: "Tab", 13: "Enter", 16: "ShiftLeft", 17: "ControlLeft",
    18: "AltLeft", 27: "Escape", 32: "Space", 33: "PageUp", 34: "PageDown",
    35: "End", 36: "Home", 37: "ArrowLeft", 38: "ArrowUp", 39: "ArrowRight",
    40: "ArrowDown", 45: "Insert", 46: "Delete", 91: "MetaLeft", 92: "MetaRight",
    106: "NumpadMultiply", 107: "NumpadAdd", 109: "NumpadSubtract",
    110: "NumpadDecimal", 111: "NumpadDivide", 186: "Semicolon", 187: "Equal",
    188: "Comma", 189: "Minus", 190: "Period", 191: "Slash", 192: "Backquote",
    219: "BracketLeft", 220: "Backslash", 221: "BracketRight", 222: "Quote",
  };
  if (vk) return virtualKeys[vk] || "Unidentified";
  if (ev.code && ev.code !== "Unidentified") return ev.code;
  const key = ev.key || "";
  if (/^[a-z]$/i.test(key)) return "Key" + key.toUpperCase();
  if (/^[0-9]$/.test(key)) return "Digit" + key;
  if (/^(Control|Shift|Alt|Meta)$/.test(key)) return key + "Left";
  return key === " " ? "Space" : key;
}

function keyEventToDisplayShortcut(ev, code = shortcutCode(ev)) {
  const modCodes = new Set([
    "ControlLeft", "ControlRight", "ShiftLeft", "ShiftRight",
    "AltLeft", "AltRight", "MetaLeft", "MetaRight",
  ]);
  if (modCodes.has(code)) return null;

  const mods = [];
  if (ev.ctrlKey) mods.push("Ctrl");
  if (ev.altKey) mods.push("Alt");
  if (ev.shiftKey) mods.push("Shift");
  if (ev.metaKey) mods.push("Win");

  let keyLabel = Object.hasOwn(CODE_TO_KEY_LABEL, code) ? CODE_TO_KEY_LABEL[code] : null;
  if (!keyLabel && /^Key[A-Z]$/.test(code)) {
    keyLabel = code.slice(3);
  } else if (!keyLabel && /^Digit[0-9]$/.test(code)) {
    keyLabel = code.slice(5);
  } else if (!keyLabel && /^(F([1-9]|1[0-9]|2[0-4])|Numpad[0-9])$/.test(code)) {
    keyLabel = code;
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
    this.recordTimer = null;
    this.savingHotkey = false;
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
      this.ctx.listen("hotkeys:captured", (ev) => {
        if (this.recordingAction) this._saveHotkey(this.recordingAction, ev.payload);
      });
      this.ctx.listen("hotkeys:failed", () => {
        this._hotkeyFeedback(this.ctx.i18n.lang === "zh" ? "热键操作失败，请检查录像和后台服务" :
          "Shortcut action failed. Check the replay and background service.", true);
      });
    }
    window.addEventListener("blur", () => this._stopRecording());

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
    setChk("set-error-reports", cfg.error_reports === true);
    setChk("set-dark-theme", cfg.dark_theme !== false);
    setChk("set-auto-backfill", cfg.auto_backfill_kills !== false);

    // Language
    setVal("set-language", cfg.language === "zh" ? "zh" : "en");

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
    setChk("set-show-ally-level", cfg.show_ally_level !== false);
    setChk("set-ally-card-details", cfg.ally_card_details === true);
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
    // Replacing the focused recorder fires blur in WebView2. Ignore status
    // redraws during capture and change the active button in place.
    if (!host || this.recordingAction) return;
    const { i18n } = this.ctx;
    const cfg = this.ctx.getSettings() || {};
    const statusMap = new Map((this.hotkeyStatuses || []).map((s) => [s.action, s]));

    host.innerHTML = HOTKEY_ROWS.map((row) => {
      const val = cfg[row.key];
      const st = statusMap.get(row.key);
      const dispText = val || i18n.tr("Not set");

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
          <button type="button" class="btn hk-trigger-btn" data-hk-trigger="${esc(row.key)}">${esc(i18n.tr(row.label))} · ${i18n.lang === "zh" ? "测试" : "Test"}</button>
          <button type="button" class="hk-recorder ${val ? "" : "unset"}"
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
            this._hotkeyFeedback(window.cxlAllyMessage(res.reason, i18n.lang), !res.shown);
          }
        } catch (e) {
          this._hotkeyFeedback(String(e), true);
        }
      });
    });

    host.querySelectorAll("button[data-hk-record]").forEach((btn) => {
      const action = btn.dataset.hkRecord;
      btn.addEventListener("click", () => {
        if (this.savingHotkey) return;
        if (this.recordingAction === action) return this._stopRecording();
        this._stopRecording();
        this.recordingAction = action;
        btn.classList.add("recording");
        btn.textContent = i18n.tr("Press shortcut");
        btn.focus();
        this.ctx.invoke("set_hotkey_recording", { active: true }).catch(() => {
          this._stopRecording();
          this._hotkeyFeedback(i18n.lang === "zh" ? "无法开始录入热键" : "Unable to start shortcut capture", true);
        });
        this.recordTimer = setTimeout(() => {
          this._stopRecording();
          this._hotkeyFeedback(i18n.lang === "zh" ? "没有收到按键，组合可能被系统或其他程序占用" :
            "No key received. Windows or another app may be using this shortcut.", true);
        }, 15000);
      });
      btn.addEventListener("keydown", async (ev) => {
        if (this.recordingAction !== action) return;
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.repeat) return;
        const code = shortcutCode(ev);
        if (code === "Process") {
          this._hotkeyFeedback(i18n.lang === "zh" ? "请切换到英文输入状态再录入热键" :
            "Switch to English input before recording the shortcut.", true);
          return;
        }
        if (code === "Escape") {
          this._stopRecording();
          return;
        }
        if (code === "Backspace" || code === "Delete") {
          await this._saveHotkey(action, null);
          return;
        }
        const combo = keyEventToDisplayShortcut(ev, code);
        if (!combo) {
          if (!/^(Control|Shift|Alt|Meta)(Left|Right)$/.test(code)) {
            this._hotkeyFeedback(i18n.lang === "zh" ? "不支持此按键，请换一个组合" :
              "Unsupported key. Try another shortcut.", true);
          }
          return;
        }
        await this._saveHotkey(action, combo);
      });
      btn.addEventListener("blur", () => {
        if (this.recordingAction === action) this._stopRecording();
      });
    });

    host.querySelectorAll("button[data-hk-clear]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await this._saveHotkey(btn.dataset.hkClear, null);
      });
    });
  }

  _stopRecording() {
    if (!this.recordingAction) return;
    const action = this.recordingAction;
    this.recordingAction = null;
    clearTimeout(this.recordTimer);
    const btn = document.querySelector("#set-hotkeys-list .recording");
    if (btn) {
      btn.classList.remove("recording");
      btn.textContent = this.ctx.getSettings()?.[action] || this.ctx.i18n.tr("Not set");
    }
    this.ctx.invoke("set_hotkey_recording", { active: false }).catch(() => {});
  }

  _hotkeyFeedback(message, error = false) {
    const status = document.getElementById("hotkey-feedback");
    status.hidden = false;
    status.textContent = message;
    status.classList.toggle("err", error);
    this.ctx.showToast(message);
  }

  async _saveHotkey(action, shortcut) {
    const { i18n } = this.ctx;
    const zh = i18n.lang === "zh";
    if (this.savingHotkey) {
      this._hotkeyFeedback(zh ? "正在保存上一个热键，请稍后重试" : "Still saving the previous shortcut. Try again.", true);
      return false;
    }
    this._stopRecording();
    this.savingHotkey = true;
    try {
      const saved = await this.ctx.invoke("sidecar_save_settings", { patch: { [action]: shortcut } });
      if (saved?.[action] !== shortcut) throw new Error("Binding was not saved");
      this.ctx.setSettings(saved);
      await this.refreshHotkeyStatuses();
      const status = this.hotkeyStatuses.find(s => s.action === action);
      if (shortcut && (!status?.registered || status.display !== shortcut)) {
        const duplicate = status?.error === "duplicate";
        this._hotkeyFeedback(duplicate
          ? (zh ? "热键组合冲突，请换一个组合" : "Duplicate shortcut. Choose another combination.")
          : (zh ? "热键已保存，但注册失败。请检查组合是否被占用" :
              "Shortcut saved but registration failed. Check whether it is already in use."), true);
        return false;
      }
      this._hotkeyFeedback(shortcut
        ? (zh ? "已保存并注册热键 " : "Saved and registered ") + shortcut
        : (zh ? "已清除热键" : "Shortcut cleared"));
      return true;
    } catch (err) {
      if (String(err) === "invalid_shortcut") {
        this._hotkeyFeedback(zh ? "热键组合不合法，请换一个组合" :
          "Invalid shortcut. Choose another combination.", true);
        return false;
      }
      const conflict = HOTKEY_ROWS.find(r => String(err) === "duplicate:" + r.key);
      this._hotkeyFeedback(conflict
        ? (zh ? `热键与「${i18n.tr(conflict.label)}」冲突，未保存` :
            `Shortcut conflicts with “${i18n.tr(conflict.label)}”. Changes were not saved.`)
        : (zh ? "热键保存失败，请检查设置文件是否可写" :
            "Could not save the shortcut. Check write access to Settings.json."), true);
      return false;
    } finally {
      this.savingHotkey = false;
      this._renderHotkeysRows();
    }
  }

  async resetAllDefaults() {
    try {
      const res = await this.ctx.invoke("sidecar_reset_settings");
      if (res && res.settings) {
        this.ctx.setSettings(res.settings);
        this.hotkeyStatuses = res.hotkey_statuses || [];
        this.ctx.applyLanguage(res.settings.language === "zh" ? "zh" : "en");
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
    on("set-error-reports", "change", (e) => {
      this.ctx.saveSettingsPatch({ error_reports: e.target.checked });
    });
    on("set-open-logs", "click", () => {
      this.ctx.invoke("open_log_folder").catch((e) => this.ctx.showToast(String(e)));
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
      this.ctx.chooseLanguage(e.target.value);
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
    on("set-show-ally-level", "change", (e) => {
      this.ctx.saveSettingsPatch({ show_ally_level: e.target.checked });
    });
    on("set-ally-card-details", "change", (e) => {
      this.ctx.saveSettingsPatch({ ally_card_details: e.target.checked });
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
