// P2-M3 Weeklies Page Controller — all 180 weekly mutations, bilingual search with Wiki aliases,
// mutator icons + descriptions, completion counter, and cycling Overlay / File buttons.

const DIFF_RANK = { Brutal: 4, Hard: 3, Normal: 2, Casual: 1, None: 0 };

function esc(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export class WeekliesController {
  constructor(ctx) {
    this.ctx = ctx; // { invoke, i18n, showToast, onCountsChanged, showOverlayByFile, showOverlayByHash, revealFile }
    this.items = [];
    this.completed = 0;
    this.total = 180;
    this.loaded = false;
    this.loading = false;
    this.filterMode = "all"; // all | completed | incomplete
    this.search = "";
    this.sort = { key: "name", desc: false };
    this.selectedName = "";
    // Per-mutation cycling state matching v35 MutationWidget.get_file(type)
    this.cycleState = new Map();
    // O(1) lookup structures & pooled inspector DOM for zero-jank rapid switching
    this._itemMap = new Map();
    this._rowMap = new Map();
    this._orderedNames = [];
    this._selectedRowEl = null;
    this._inspectorDom = null;
    this._pendingInspectorItem = undefined;
    this._inspectorRaf = 0;
    this._preloadedIconUrls = new Set();
    this._preloadedImages = [];
    this._hostBound = false;
  }

  init() {
    const searchEl = document.getElementById("weeklies-search");
    if (searchEl) {
      searchEl.addEventListener("input", () => {
        this.search = searchEl.value.trim();
        this.render();
      });
    }

    document.querySelectorAll(".weeklies-filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.setFilter(btn.dataset.filter || "all");
      });
    });

    this._bindHostEvents();

    window.cxlWeekliesSearch = (q) => {
      this.search = String(q || "").trim();
      const el = document.getElementById("weeklies-search");
      if (el) el.value = this.search;
      this.render();
      return this.getFilteredItems().length;
    };
    window.cxlWeekliesFilter = (mode) => {
      this.setFilter(mode || "all");
      return this.getFilteredItems().length;
    };
    window.cxlWeekliesSelect = (name) => {
      return this.selectItem(name, { scrollIntoView: true });
    };
    window.cxlWeekliesStep = (delta) => {
      return this.stepSelection(Number(delta) || 0);
    };
  }

  _bindHostEvents() {
    if (this._hostBound) return;
    this._hostBound = true;
    const host = document.getElementById("weeklies-body");
    if (host) {
      host.tabIndex = 0;
      host.addEventListener("click", async (ev) => {
        const sortTh = ev.target.closest("th[data-wsort]");
        if (sortTh && host.contains(sortTh)) {
          this._toggleSort(sortTh.dataset.wsort, sortTh.dataset.defdesc === "1");
          return;
        }
        const ovBtn = ev.target.closest("button[data-wk-overlay]");
        if (ovBtn && host.contains(ovBtn)) {
          ev.stopPropagation();
          await this._handleAction(ovBtn.dataset.wkOverlay, 1);
          return;
        }
        const fileBtn = ev.target.closest("button[data-wk-file]");
        if (fileBtn && host.contains(fileBtn)) {
          ev.stopPropagation();
          await this._handleAction(fileBtn.dataset.wkFile, 2);
          return;
        }
        const tr = ev.target.closest("tr[data-wk-name]");
        if (tr && host.contains(tr)) {
          this.selectItem(tr.dataset.wkName, { scrollIntoView: false });
        }
      });
    }

    document.addEventListener("keydown", (ev) => {
      const page = document.getElementById("page-weeklies");
      if (!page || !page.classList.contains("active")) return;
      const ae = document.activeElement;
      if (ae && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA" || ae.tagName === "SELECT")) {
        return;
      }
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        this.stepSelection(1);
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        this.stepSelection(-1);
      } else if (ev.key === "PageDown") {
        ev.preventDefault();
        this.stepSelection(10);
      } else if (ev.key === "PageUp") {
        ev.preventDefault();
        this.stepSelection(-10);
      } else if (ev.key === "Home" && this._orderedNames.length) {
        ev.preventDefault();
        this.selectItem(this._orderedNames[0], { scrollIntoView: true });
      } else if (ev.key === "End" && this._orderedNames.length) {
        ev.preventDefault();
        this.selectItem(this._orderedNames[this._orderedNames.length - 1], { scrollIntoView: true });
      }
    });
  }

  async _handleAction(name, actionType) {
    const item = this._itemMap.get(name);
    if (!item) return;
    const { i18n } = this.ctx;
    const next = this._nextReplayFor(item, actionType);
    if (!next) return;
    if (actionType === 1) {
      if (next.total > 1) {
        this.ctx.showToast(
          i18n.lang === "zh"
            ? `${i18n.weeklyTitle(item.name)}：第 ${next.index + 1}/${next.total} 局`
            : `${item.name}: replay ${next.index + 1}/${next.total}`
        );
      }
      if (next.replay.hash && this.ctx.showOverlayByHash) {
        await this.ctx.showOverlayByHash(next.replay.hash);
      } else if (this.ctx.showOverlayByFile) {
        await this.ctx.showOverlayByFile(next.replay.file);
      }
    } else if (actionType === 2) {
      if (next.total > 1) {
        this.ctx.showToast(
          i18n.lang === "zh"
            ? `${i18n.weeklyTitle(item.name)}：定位第 ${next.index + 1}/${next.total} 局`
            : `${item.name}: locating replay ${next.index + 1}/${next.total}`
        );
      }
      if (this.ctx.revealFile) {
        await this.ctx.revealFile(next.replay.file);
      }
    }
  }

  _preloadMutatorIcons() {
    const { i18n } = this.ctx;
    const urls = [];
    for (const item of this.items) {
      for (const m of item.mutators || []) {
        const url = i18n.mutatorIconUrl(m);
        if (url && !this._preloadedIconUrls.has(url)) {
          this._preloadedIconUrls.add(url);
          urls.push(url);
        }
      }
    }
    if (!urls.length) return;
    const schedule = window.requestIdleCallback || ((fn) => setTimeout(fn, 16));
    let idx = 0;
    const pump = () => {
      const end = Math.min(idx + 8, urls.length);
      for (; idx < end; idx++) {
        const img = new Image();
        img.decoding = "async";
        img.src = urls[idx];
        if (typeof img.decode === "function") img.decode().catch(() => {});
        this._preloadedImages.push(img);
      }
      if (idx < urls.length) schedule(pump);
    };
    schedule(pump);
  }

  stepSelection(delta) {
    const n = this._orderedNames.length;
    if (!n) return false;
    const curIdx = this._orderedNames.indexOf(this.selectedName);
    const nextIdx =
      curIdx < 0
        ? delta >= 0 ? 0 : n - 1
        : Math.max(0, Math.min(n - 1, curIdx + delta));
    return this.selectItem(this._orderedNames[nextIdx], { scrollIntoView: true });
  }

  selectItem(name, opts = {}) {
    const item = this._itemMap.get(name);
    const tr = this._rowMap.get(name);
    if (!item || !tr) return false;
    if (this.selectedName !== name || this._selectedRowEl !== tr) {
      this._selectedRowEl?.classList.remove("selected");
      tr.classList.add("selected");
      this._selectedRowEl = tr;
      this.selectedName = name;
      this._scheduleInspector(item);
    }

    if (opts.scrollIntoView) {
      const host = document.getElementById("weeklies-body");
      if (host) {
        const top = host.getBoundingClientRect().top + host.clientTop;
        const header = host.querySelector("thead th");
        const viewTop = header ? header.getBoundingClientRect().bottom : top;
        const viewBottom = top + host.clientHeight;
        const row = tr.getBoundingClientRect();
        if (row.top < viewTop) {
          host.scrollTop -= Math.ceil(viewTop - row.top);
        } else if (row.bottom > viewBottom) {
          host.scrollTop += Math.ceil(row.bottom - viewBottom);
        }
      }
    }
    return true;
  }

  _scheduleInspector(item) {
    this._pendingInspectorItem = item;
    if (this._inspectorRaf) return;
    this._inspectorRaf = requestAnimationFrame(() => {
      this._inspectorRaf = 0;
      const target = this._pendingInspectorItem;
      this._pendingInspectorItem = undefined;
      this.renderInspector(target);
    });
  }

  setFilter(mode) {
    this.filterMode = mode;
    document.querySelectorAll(".weeklies-filter-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.filter === mode);
    });
    this.render();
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
      const res = await this.ctx.invoke("sidecar_get_weeklies");
      this.items = Array.isArray(res.items) ? res.items : [];
      this.completed = Number(res.completed || 0);
      this.total = Number(res.total || this.items.length || 180);
      this.loaded = true;
      if (this.ctx.onCountsChanged) {
        this.ctx.onCountsChanged(this.completed, this.total);
      }
      this.render();
      this._preloadMutatorIcons();
    } catch (e) {
      const host = document.getElementById("weeklies-body");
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

  _nextReplayFor(item, actionType) {
    const replays = item.replays || [];
    if (!replays.length) return null;
    let st = this.cycleState.get(item.name);
    if (!st) {
      st = { iter: 0, lastType: null };
      this.cycleState.set(item.name, st);
    }
    if (st.lastType === actionType) {
      st.iter = (st.iter + 1) % replays.length;
    } else {
      st.lastType = actionType;
      st.iter = st.iter % replays.length;
    }
    return { replay: replays[st.iter], index: st.iter, total: replays.length };
  }

  getFilteredItems() {
    const { i18n } = this.ctx;
    const q = this.search.toLowerCase();
    const tokens = q ? q.split(/\s+/).filter(Boolean) : [];

    const filtered = this.items.filter((item) => {
      if (this.filterMode === "completed" && item.wins <= 0) return false;
      if (this.filterMode === "incomplete" && item.wins > 0) return false;
      if (tokens.length) {
        const hayParts = [
          i18n.weeklySearchTokens(item.name),
          item.map.toLowerCase(),
          (i18n.maps[item.map] || "").toLowerCase(),
        ];
        for (const m of item.mutators || []) {
          hayParts.push(m.toLowerCase());
          const canonical = i18n.aliases[m] || m;
          hayParts.push((i18n.mutators[canonical] || "").toLowerCase());
        }
        const hay = hayParts.join(" ");
        for (const tok of tokens) {
          if (!hay.includes(tok)) return false;
        }
      }
      return true;
    });

    const { key, desc } = this.sort;
    filtered.sort((a, b) => {
      let va, vb;
      if (key === "name") {
        va = (i18n.weeklyTitle(a.name) || a.name).toLowerCase();
        vb = (i18n.weeklyTitle(b.name) || b.name).toLowerCase();
      } else if (key === "map") {
        va = (i18n.mapName(a.map) || a.map).toLowerCase();
        vb = (i18n.mapName(b.map) || b.map).toLowerCase();
      } else if (key === "wins") {
        va = a.wins;
        vb = b.wins;
      } else if (key === "losses") {
        va = a.losses;
        vb = b.losses;
      } else if (key === "winrate") {
        va = a.winrate;
        vb = b.winrate;
      } else if (key === "diff") {
        va = DIFF_RANK[a.diff] || 0;
        vb = DIFF_RANK[b.diff] || 0;
      } else {
        va = a.index;
        vb = b.index;
      }
      let cmp = typeof va === "string" ? va.localeCompare(vb, i18n.lang === "zh" ? "zh-Hans-CN" : "en") : (va - vb);
      if (cmp === 0) cmp = a.name.localeCompare(b.name);
      return desc ? -cmp : cmp;
    });
    return filtered;
  }

  _sortIndicator(key) {
    if (this.sort.key !== key) return "";
    return this.sort.desc ? " ▼" : " ▲";
  }

  _toggleSort(key, defaultDesc = false) {
    if (this.sort.key === key) {
      this.sort.desc = !this.sort.desc;
    } else {
      this.sort = { key, desc: defaultDesc };
    }
    this.render();
  }

  render() {
    const { i18n } = this.ctx;
    const rows = this.getFilteredItems();

    // Update header summary + progress bar
    const summaryEl = document.getElementById("weeklies-progress-text");
    const barFill = document.getElementById("weeklies-progress-fill");
    const pct = this.total ? Math.round((this.completed / this.total) * 100) : 0;
    if (summaryEl) {
      summaryEl.textContent =
        i18n.lang === "zh"
          ? `已完成 ${this.completed} / ${this.total} (${pct}%)`
          : `Completed ${this.completed} / ${this.total} (${pct}%)`;
    }
    if (barFill) {
      barFill.style.width = `${pct}%`;
    }

    const shownEl = document.getElementById("weeklies-shown-count");
    if (shownEl) {
      shownEl.textContent =
        i18n.lang === "zh"
          ? `显示 ${rows.length} / ${this.total}`
          : `${rows.length} of ${this.total}`;
    }

    const searchEl = document.getElementById("weeklies-search");
    if (searchEl) searchEl.placeholder = i18n.tr("Search weeklies");

    // Ensure a valid selected item for the bottom mutator description drawer
    if (!rows.some((r) => r.name === this.selectedName)) {
      this.selectedName = rows.length ? rows[0].name : "";
    }

    const host = document.getElementById("weeklies-body");
    if (!host) return;

    if (!rows.length) {
      this._itemMap.clear();
      this._rowMap.clear();
      this._orderedNames = [];
      this._selectedRowEl = null;
      host.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching weekly mutations"))}</div>`;
      this.renderInspector(null);
      return;
    }

    const th = (key, label, cls = "", defDesc = false) =>
      `<th class="${cls} sortable" data-wsort="${key}" data-defdesc="${defDesc ? "1" : "0"}">${esc(label)}${this._sortIndicator(key)}</th>`;

    const trHtml = rows
      .map((item) => {
        const title = i18n.weeklyTitle(item.name);
        const mapLabel = i18n.mapName(item.map);
        const totalGames = item.wins + item.losses;
        const wrText = totalGames ? `${Math.round(item.winrate * 100)}%` : "—";
        const diffLabel = item.diff && item.diff !== "None" ? i18n.difficultyText(item.diff) : i18n.tr("None");
        const statusCls =
          item.diff === "Brutal" ? "wk-brutal" : item.diff && item.diff !== "None" ? "wk-done" : "wk-none";
        const selectedCls = item.name === this.selectedName ? "selected" : "";

        const fbIcon = i18n.mutatorFallbackIconUrl();
        const pills = (item.mutators || [])
          .map((m) => {
            const mLabel = i18n.mutatorName(m);
            const desc = i18n.mutatorDesc(m);
            const tip = desc ? `${mLabel}: ${desc}` : mLabel;
            return `<span class="wk-mut-pill" data-mutator-id="${esc(m)}" title="${esc(tip)}"><img class="wk-mut-ico" src="${i18n.mutatorIconUrl(m)}" alt="" loading="lazy" decoding="async" onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src='${fbIcon}';}" /><span>${esc(mLabel)}</span></span>`;
          })
          .join("");

        const nFiles = (item.replays || []).length;
        const countBadge = nFiles > 1 ? `<span class="wk-count-tag">×${nFiles}</span>` : "";
        const actions = nFiles
          ? `<div class="wk-actions">
               <button class="btn wk-btn" data-wk-overlay="${esc(item.name)}">${esc(i18n.tr("Overlay"))}${countBadge}</button>
               <button class="btn wk-btn" data-wk-file="${esc(item.name)}">${esc(i18n.tr("File"))}</button>
             </div>`
          : `<span class="muted">—</span>`;

        return `
          <tr class="wk-row ${statusCls} ${selectedCls}" data-wk-name="${esc(item.name)}">
            <td class="wk-name-cell"><div class="wk-title">${esc(title)}</div></td>
            <td class="wk-map-cell">${esc(mapLabel)}</td>
            <td class="num center">${item.wins}</td>
            <td class="num center">${item.losses}</td>
            <td class="num center">${esc(wrText)}</td>
            <td class="center"><span class="wk-diff-badge ${statusCls}">${esc(diffLabel)}</span></td>
            <td class="wk-muts-cell"><div class="wk-mut-list">${pills}</div></td>
            <td class="wk-act-cell">${actions}</td>
          </tr>`;
      })
      .join("");

    host.innerHTML = `
      <table class="data-table wk-table">
        <thead>
          <tr>
            ${th("name", i18n.tr("Mutation name"), "", false)}
            ${th("map", i18n.tr("Map"), "", false)}
            ${th("wins", i18n.tr("W"), "center", true)}
            ${th("losses", i18n.tr("L"), "center", true)}
            ${th("winrate", i18n.tr("Winrate"), "center", true)}
            ${th("diff", i18n.tr("Highest completed"), "center", true)}
            <th>${esc(i18n.tr("Mutators"))}</th>
            <th class="right">${esc(i18n.tr("Actions"))}</th>
          </tr>
        </thead>
        <tbody>${trHtml}</tbody>
      </table>`;

    this._itemMap = new Map(rows.map((r) => [r.name, r]));
    this._rowMap = new Map();
    this._orderedNames = rows.map((r) => r.name);
    this._selectedRowEl = null;

    const tbody = host.querySelector("tbody");
    if (tbody) {
      const trs = tbody.children;
      for (let i = 0; i < trs.length; i++) {
        const tr = trs[i];
        const nm = tr.dataset.wkName;
        if (nm) {
          this._rowMap.set(nm, tr);
          if (nm === this.selectedName) this._selectedRowEl = tr;
        }
      }
    }

    if (this._inspectorRaf) {
      cancelAnimationFrame(this._inspectorRaf);
      this._inspectorRaf = 0;
    }
    this.renderInspector(this._itemMap.get(this.selectedName) || rows[0] || null);
  }

  _createCardSlot(fbIcon) {
    const card = document.createElement("div");
    card.className = "wk-desc-card";
    const img = document.createElement("img");
    img.className = "wk-desc-ico";
    img.alt = "";
    img.decoding = "async";
    img.onerror = () => {
      if (!img.dataset.fb) {
        img.dataset.fb = "1";
        img.src = fbIcon;
      }
    };
    const body = document.createElement("div");
    body.className = "wk-desc-body";
    const nameEl = document.createElement("div");
    nameEl.className = "wk-desc-name";
    const textEl = document.createElement("div");
    textEl.className = "wk-desc-text";
    body.appendChild(nameEl);
    body.appendChild(textEl);
    card.appendChild(img);
    card.appendChild(body);
    return { card, img, nameEl, textEl, lastSrc: "" };
  }

  _ensureInspectorDom(panel) {
    if (this._inspectorDom && this._inspectorDom.panel === panel && panel.contains(this._inspectorDom.head)) {
      return this._inspectorDom;
    }
    const fbIcon = this.ctx.i18n.mutatorFallbackIconUrl();
    panel.textContent = "";

    const head = document.createElement("div");
    head.className = "wk-insp-head";
    const titleEl = document.createElement("span");
    titleEl.className = "wk-insp-title";
    const mapEl = document.createElement("span");
    mapEl.className = "muted";
    const diffEl = document.createElement("span");
    diffEl.className = "wk-diff-badge";
    const wlEl = document.createElement("span");
    wlEl.className = "muted num";
    wlEl.style.marginLeft = "auto";
    head.appendChild(titleEl);
    head.appendChild(mapEl);
    head.appendChild(diffEl);
    head.appendChild(wlEl);

    const grid = document.createElement("div");
    grid.className = "wk-desc-grid";
    const pool = [];
    for (let i = 0; i < 6; i++) {
      const slot = this._createCardSlot(fbIcon);
      slot.card.style.display = "none";
      grid.appendChild(slot.card);
      pool.push(slot);
    }

    panel.appendChild(head);
    panel.appendChild(grid);
    this._inspectorDom = { panel, head, titleEl, mapEl, diffEl, wlEl, grid, pool, fbIcon };
    return this._inspectorDom;
  }

  renderInspector(item) {
    const panel = document.getElementById("weeklies-inspector");
    if (!panel) return;
    const dom = this._ensureInspectorDom(panel);
    const { i18n } = this.ctx;

    if (!item) {
      dom.head.style.display = "none";
      dom.grid.style.display = "none";
      return;
    }
    dom.head.style.display = "";
    dom.grid.style.display = "";

    const title = i18n.weeklyTitle(item.name);
    const mapLabel = i18n.mapName(item.map);
    const diffLabel = item.diff && item.diff !== "None" ? i18n.difficultyText(item.diff) : i18n.tr("None");
    const statusCls =
      item.diff === "Brutal" ? "wk-brutal" : item.diff && item.diff !== "None" ? "wk-done" : "wk-none";
    const wlText = i18n.lang === "zh" ? `${item.wins} 胜 / ${item.losses} 负` : `${item.wins}W / ${item.losses}L`;

    dom.titleEl.textContent = title;
    dom.mapEl.textContent = `· ${mapLabel}`;
    dom.diffEl.className = `wk-diff-badge ${statusCls}`;
    dom.diffEl.textContent = diffLabel;
    dom.wlEl.textContent = wlText;

    const mutators = item.mutators || [];
    while (dom.pool.length < mutators.length) {
      const slot = this._createCardSlot(dom.fbIcon);
      dom.grid.appendChild(slot.card);
      dom.pool.push(slot);
    }
    const emptyDesc = i18n.lang === "zh" ? "暂无详细说明" : "No description available";
    for (let i = 0; i < dom.pool.length; i++) {
      const slot = dom.pool[i];
      if (i < mutators.length) {
        const m = mutators[i];
        const mLabel = i18n.mutatorName(m);
        const desc = i18n.mutatorDesc(m) || emptyDesc;
        const iconUrl = i18n.mutatorIconUrl(m);
        slot.card.style.display = "";
        slot.card.dataset.mutatorId = m;
        if (slot.lastSrc !== iconUrl) {
          slot.img.dataset.fb = "";
          slot.img.src = iconUrl;
          slot.lastSrc = iconUrl;
        }
        slot.nameEl.textContent = mLabel;
        slot.textEl.textContent = desc;
      } else {
        slot.card.style.display = "none";
      }
    }
    panel.scrollTop = 0;
  }
}
