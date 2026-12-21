// P2-M4 Players Page Controller — sortable player winrate table, expandable per-handle rows,
// inline note editing saved to dev Settings.json, strict privacy masking for screenshots.

function esc(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function pad3(n) {
  return String(n).padStart(3, "0");
}

export class PlayersController {
  constructor(ctx) {
    this.ctx = ctx;
    this.savingOwnHandles = false;
    this.players = [];
    this.total = 0;
    this.notesCount = 0;
    this.pendingNotes = new Map();
    this.revision = 0;
    this.loaded = false;
    this.loading = false;
    this.search = "";
    this.notesOnly = false;
    this.sort = { key: "wins", desc: true };
    this.expanded = new Set();
  }

  init() {
    const searchEl = document.getElementById("players-search");
    if (searchEl) {
      searchEl.addEventListener("input", () => {
        this.search = searchEl.value.trim();
        this.render();
      });
    }
    const notesChk = document.getElementById("players-notes-only");
    if (notesChk) {
      notesChk.addEventListener("change", () => {
        this.notesOnly = notesChk.checked;
        this.render();
      });
    }

    window.cxlPlayersSearch = (q) => {
      this.search = String(q || "").trim();
      const el = document.getElementById("players-search");
      if (el) el.value = this.search;
      this.render();
      return this.getFilteredPlayers().length;
    };
    window.cxlPlayersExpandIndex = (idx) => {
      const list = this.getFilteredPlayers();
      if (list[idx]) {
        this.expanded.add(list[idx].name);
        this.render();
      }
    };
  }

  async ensureLoaded() {
    if (this.loaded) {
      this.render();
      return;
    }
    await this.refresh();
  }

  async refresh() {
    if (this.loading) return;
    this.loading = true;
    try {
      // A save may finish while an older player snapshot is on its way.
      let revision, res;
      do {
        revision = this.revision;
        res = await this.ctx.invoke("sidecar_get_players");
      } while (revision !== this.revision);
      this.players = Array.isArray(res.players) ? res.players : [];
      for (const p of this.players) {
        const edit = this.pendingNotes.get(p.name);
        if (edit) p.note = edit.value;
      }
      this.total = Number(res.total || this.players.length || 0);
      this.notesCount = Number(res.notes_count || 0);
      this.loaded = true;
      if (this.ctx.onCountsChanged) {
        this.ctx.onCountsChanged(this.total);
      }
      this.render();
    } catch (e) {
      const host = document.getElementById("players-body");
      const errPfx = this.ctx.i18n.lang === "zh" ? "错误：" : "Error: ";
      if (host) host.innerHTML = `<div class="empty-state">${errPfx}${esc(e)}</div>`;
    } finally {
      this.loading = false;
    }
  }

  onLanguageChanged() {
    if (!this.loaded) return;
    this.render();
  }

  onMaskChanged() {
    if (!this.loaded) return;
    this.render();
  }

  _displayName(p) {
    const { i18n, isMasked } = this.ctx;
    if (isMasked && isMasked()) {
      if (p.is_main) return i18n.lang === "zh" ? "测试本人" : "Main Player";
      return i18n.lang === "zh" ? `玩家 #${pad3(p.index)}` : `Player #${pad3(p.index)}`;
    }
    return p.name;
  }

  _displayHandle(h, pIdx, hIdx) {
    const { isMasked } = this.ctx;
    const regionLabel = h.region ? this.ctx.i18n.tr(h.region) : "?";
    if (isMasked && isMasked()) {
      const regCode = { NA: 1, EU: 2, KR: 3, CN: 5, PTR: 98 }[h.region] || 1;
      return `${regCode}-S2-1-****${pad3(pIdx * 10 + hIdx)} (${regionLabel})`;
    }
    return `${h.handle} (${regionLabel})`;
  }

  _displayNote(p) {
    const { i18n, isMasked } = this.ctx;
    if (!p.note) return "";
    if (isMasked && isMasked()) {
      return i18n.lang === "zh" ? "[已脱敏备注]" : "[Masked note]";
    }
    return p.note;
  }

  getFilteredPlayers() {
    const { i18n, isMasked } = this.ctx;
    const masked = !!(isMasked && isMasked());
    const q = this.search.toLowerCase();

    const filtered = this.players.filter((p) => {
      if (this.notesOnly && !(p.note && p.note.trim())) return false;
      if (q) {
        const hay = masked
          ? `${this._displayName(p)} ${this._displayNote(p)} ${p.commander} ${i18n.term(p.commander)}`.toLowerCase()
          : `${p.name} ${p.note || ""} ${p.commander} ${i18n.term(p.commander)} ${(p.handles || []).map((h) => h.handle).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const { key, desc } = this.sort;
    filtered.sort((a, b) => {
      let va, vb;
      if (key === "name") {
        va = this._displayName(a).toLowerCase();
        vb = this._displayName(b).toLowerCase();
      } else if (key === "commander") {
        va = (i18n.term(a.commander) || a.commander || "").toLowerCase();
        vb = (i18n.term(b.commander) || b.commander || "").toLowerCase();
      } else if (key === "note") {
        va = (this._displayNote(a) || "").toLowerCase();
        vb = (this._displayNote(b) || "").toLowerCase();
      } else {
        va = Number(a[key] || 0);
        vb = Number(b[key] || 0);
      }
      let cmp = typeof va === "string" ? va.localeCompare(vb, i18n.lang === "zh" ? "zh-Hans-CN" : "en") : (va - vb);
      if (cmp === 0) cmp = (b.wins - a.wins) || (a.index - b.index);
      return desc ? -cmp : cmp;
    });
    return filtered;
  }

  _sortIndicator(key) {
    if (this.sort.key !== key) return "";
    return this.sort.desc ? " ▼" : " ▲";
  }

  _toggleSort(key, defaultDesc = true) {
    if (this.sort.key === key) {
      this.sort.desc = !this.sort.desc;
    } else {
      this.sort = { key, desc: defaultDesc };
    }
    this.render();
  }

  async _commitNote(playerName, newValue, statusEl) {
    const { invoke, i18n, showToast } = this.ctx;
    const item = this.players.find((p) => p.name === playerName);
    const cleaned = String(newValue || "").trim();
    if (!item || (item.note || "") === cleaned) return;
    // Blur fires before the next click can rebuild the table. Keep the latest
    // value visible and serialize saves for the same player.
    const previous = item.note || "";
    item.note = cleaned;
    const pending = this.pendingNotes.get(playerName);
    if (pending) {
      pending.value = cleaned;
      return;
    }

    const edit = { saved: previous, value: cleaned };
    this.pendingNotes.set(playerName, edit);
    try {
      while (edit.value !== edit.saved) {
        const note = edit.value;
        let res;
        try {
          res = await invoke("sidecar_save_player_note", { player: playerName, note });
        } catch (e) {
          if (edit.value !== note) continue;
          const current = this.players.find((p) => p.name === playerName);
          if (current) current.note = edit.saved;
          // Don't destroy a newer draft or the focus in another note field.
          for (const input of document.querySelectorAll("input.pl-note-input")) {
            if (input.dataset.notePlayer === playerName && !input.readOnly && input.value.trim() === note) {
              input.value = edit.saved;
            }
          }
          showToast((i18n.lang === "zh" ? "备注保存失败：" : "Could not save note: ") + String(e));
          return;
        }
        edit.saved = note;
        this.revision++;
        this.notesCount = Number(res.notes_count || 0);
        this._updateMeta();
      }
      if (statusEl?.isConnected) {
        statusEl.textContent = i18n.tr("Saved");
        statusEl.classList.add("show");
        setTimeout(() => statusEl.classList.remove("show"), 1400);
      }
    } finally {
      this.pendingNotes.delete(playerName);
    }
  }

  async _toggleOwn(player) {
    if (this.savingOwnHandles) return;
    const own = new Set(this.ctx.getSettings().own_handles || []);
    for (const { handle } of player.handles) {
      if (!handle) continue;
      if (player.marked_own) own.delete(handle);
      else own.add(handle);
    }
    this.savingOwnHandles = true;
    try {
      const saved = await this.ctx.saveSettingsPatch({ own_handles: [...own] });
      if (!saved) return;
      this.revision++;
      await this.ctx.onOwnHandlesChanged();
    } finally {
      this.savingOwnHandles = false;
    }
  }

  _updateMeta() {
    const { i18n } = this.ctx;
    const metaEl = document.getElementById("players-summary-meta");
    if (metaEl) {
      metaEl.textContent =
        i18n.lang === "zh"
          ? `共 ${this.total} 位玩家 · ${this.notesCount} 条备注`
          : `${this.total} players · ${this.notesCount} notes`;
    }
  }

  render() {
    const { i18n, isMasked } = this.ctx;
    const masked = !!(isMasked && isMasked());
    const rows = this.getFilteredPlayers();

    this._updateMeta();
    const shownEl = document.getElementById("players-shown-count");
    if (shownEl) {
      shownEl.textContent =
        i18n.lang === "zh" ? `显示 ${rows.length} / ${this.total}` : `${rows.length} of ${this.total}`;
    }
    const searchEl = document.getElementById("players-search");
    if (searchEl) searchEl.placeholder = i18n.tr("Search for players");

    const host = document.getElementById("players-body");
    if (!host) return;

    if (!rows.length) {
      host.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching players"))}</div>`;
      return;
    }

    const th = (key, label, cls = "", defDesc = true) =>
      `<th class="${cls} sortable" data-psort="${key}" data-defdesc="${defDesc ? "1" : "0"}">${esc(label)}${this._sortIndicator(key)}</th>`;

    const trChunks = [];
    for (const p of rows) {
      const isExp = this.expanded.has(p.name);
      const dispName = this._displayName(p);
      const dispNote = this._displayNote(p);
      const wrPct = Math.round(p.winrate * 100);
      const wrCls = p.winrate >= 0.75 ? "wr-high" : p.winrate < 0.4 ? "wr-low" : "";
      const cmdLabel = p.commander ? i18n.term(p.commander) : "—";
      const freqText = p.commander ? `${Math.round(p.frequency * 100)}%` : "—";
      const killsText = `${Math.round(p.kills * 100)}%`;
      const apmText = `${Math.round(p.apm)}`;
      const agoText = p.last_ago ? i18n.formatAgo(p.last_ago) : "";
      const nameTip = agoText ? `${i18n.tr("Last played")}: ${agoText}` : "";
      const mainTag = p.is_main ? `<span class="pl-main-tag">${esc(i18n.tr("You"))}</span>` : "";
      const handleCountTag =
        (p.handles || []).length > 1
          ? `<span class="pl-handle-cnt num">${p.handles.length}</span>`
          : "";

      trChunks.push(`
        <tr class="pl-row ${isExp ? "expanded" : ""}" data-pl-name="${esc(p.name)}">
          <td class="pl-name-cell" title="${esc(nameTip)}">
            <div class="pl-name-wrap">
              <span class="pl-chev">${isExp ? "▾" : "▸"}</span>
              <span class="pl-name">${esc(dispName)}</span>
              ${mainTag}${handleCountTag}
            </div>
          </td>
          <td class="num center">${p.wins}</td>
          <td class="num center">${p.losses}</td>
          <td class="num center ${wrCls}">${wrPct}%</td>
          <td class="num center">${apmText}</td>
          <td class="num center">${killsText}</td>
          <td class="center">${esc(cmdLabel)}</td>
          <td class="num center">${freqText}</td>
          <td class="pl-note-cell">
            <div class="pl-note-wrap">
              <input class="pl-note-input" type="text" data-note-player="${esc(p.name)}"
                     value="${esc(dispNote)}" placeholder="${esc(i18n.tr("Add note…"))}" ${masked ? "readonly" : ""} />
              <span class="pl-saved-tag"></span>
            </div>
          </td>
        </tr>`);

      if (isExp && Array.isArray(p.handles)) {
        if (p.handles.some(h => h.handle)) {
          const action = i18n.tr(p.marked_own ? "Unmark" : "Mark as my account");
          trChunks.push(`
            <tr class="pl-sub-row">
              <td colspan="9">
                <button type="button" class="btn compact-btn" data-own-player="${esc(p.name)}" ${this.ctx.canMarkOwn() ? "" : "disabled"}>${esc(action)}</button>
                ${p.handles.length > 1 ? esc(i18n.tr("Applies to all accounts listed below.")) : ""}
              </td>
            </tr>`);
        }
        p.handles.forEach((h, hIdx) => {
          const hLabel = this._displayHandle(h, p.index, hIdx + 1);
          const hAgo = h.last_ago ? i18n.formatAgo(h.last_ago) : "";
          const hCmd = h.commander ? i18n.term(h.commander) : "—";
          const hFreq = h.commander ? `${Math.round(h.frequency * 100)}%` : "—";
          trChunks.push(`
            <tr class="pl-sub-row">
              <td class="pl-sub-handle num">${esc(hLabel)}</td>
              <td class="num center">${h.wins}</td>
              <td class="num center">${h.losses}</td>
              <td class="num center">${Math.round(h.winrate * 100)}%</td>
              <td class="num center">${Math.round(h.apm)}</td>
              <td class="num center">${Math.round(h.kills * 100)}%</td>
              <td class="center">${esc(hCmd)}</td>
              <td class="num center">${hFreq}</td>
              <td class="pl-sub-ago muted">${hAgo ? `${esc(i18n.tr("Last played"))}: ${esc(hAgo)}` : ""}</td>
            </tr>`);
        });
      }
    }

    host.innerHTML = `
      <table class="data-table pl-table">
        <thead>
          <tr>
            ${th("name", i18n.tr("Name"), "", false)}
            ${th("wins", i18n.tr("Wins"), "center", true)}
            ${th("losses", i18n.tr("Losses"), "center", true)}
            ${th("winrate", i18n.tr("Winrate"), "center", true)}
            ${th("apm", i18n.tr("APM"), "center", true)}
            ${th("kills", i18n.tr("Kills"), "center", true)}
            ${th("commander", i18n.tr("#1 Com"), "center", false)}
            ${th("frequency", i18n.tr("Frequency"), "center", true)}
            ${th("note", i18n.tr("Player note"), "", false)}
          </tr>
        </thead>
        <tbody>${trChunks.join("")}</tbody>
      </table>`;

    host.querySelectorAll("th[data-psort]").forEach((el) => {
      el.addEventListener("click", () => {
        this._toggleSort(el.dataset.psort, el.dataset.defdesc === "1");
      });
    });

    host.querySelectorAll("tr.pl-row[data-pl-name]").forEach((tr) => {
      tr.addEventListener("click", (ev) => {
        if (ev.target.closest("input")) return;
        const pname = tr.dataset.plName;
        if (this.expanded.has(pname)) {
          this.expanded.delete(pname);
        } else {
          this.expanded.add(pname);
        }
        this.render();
      });
    });

    host.querySelectorAll("button[data-own-player]").forEach((button) => {
      button.addEventListener("click", async () => {
        const player = this.players.find(p => p.name === button.dataset.ownPlayer);
        if (!player) return;
        button.disabled = true;
        try {
          await this._toggleOwn(player);
        } finally {
          button.disabled = false;
        }
      });
    });

    host.querySelectorAll("input.pl-note-input").forEach((inp) => {
      const pname = inp.dataset.notePlayer;
      const tag = inp.parentElement?.querySelector(".pl-saved-tag");
      inp.addEventListener("click", (ev) => ev.stopPropagation());
      inp.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          inp.blur();
        }
      });
      inp.addEventListener("blur", () => {
        if (masked) return;
        this._commitNote(pname, inp.value, tag);
      });
    });
  }
}
