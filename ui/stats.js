// P2-M2 Statistics Page Controller — aligned 1:1 with v35 StatsTab + statistics_page.py

const COMMANDER_ART = {
  "Han & Horner": "Horner",
  "Han and Horner": "Horner",
};

const labelOrder = {
  zh: new Intl.Collator("zh-CN"),
  en: new Intl.Collator("en"),
};

function esc(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtInt(n) {
  if (n == null || typeof n === "string") return n == null ? "—" : n;
  return Math.round(n).toLocaleString("en-US");
}

function artName(cmd) {
  return COMMANDER_ART[cmd] || cmd || "";
}

export class StatisticsController {
  constructor(ctx) {
    this.ctx = ctx; // { invoke, i18n, showToast, isMasked, showOverlayByFile, showOverlayByHash, revealFile, saveSettingsPatch }
    this.data = null;
    this.loaded = false;
    this.loading = false;
    this.activeTab = "maps";
    this.selectedMap = "";
    this.selectedMyCmd = "";
    this.selectedAllyCmd = "";
    this.unitSide = "main";
    this.unitCommander = "";
    this.amonSearch = "";
    this.mapSort = { key: "map_name", desc: false };
    this.myCmdSort = { key: "commander", desc: false };
    this.comparisonSort = { key: "games", desc: true };
    this.comparisonRows = null;
    this.comparisonRequest = 0;
    this.allyCmdSort = { key: "commander", desc: false };
    this.unitSort = { key: "unit", desc: false };
    this.amonSort = { key: "created", desc: true };
    this.filters = {
      diff_casual: true,
      diff_normal: true,
      diff_hard: true,
      diff_brutal: true,
      diff_brutal_plus: true,
      plus_range: "Brutal+",
      region_na: true,
      region_eu: true,
      region_kr: true,
      region_cn: true,
      type_normal: true,
      type_mutation: true,
      wins_only: false,
      dual_main: false,
      sub_15: true,
      over_15: true,
      all_historic: true,
      min_length: 0,
      max_length: 0,
      date_from: "",
      date_to: "",
      player: "",
    };
    this._debouncedTimer = null;
  }

  init() {
    this._wireFilterControls();
    this._wireSubTabs();
    const btnDump = document.getElementById("stats-btn-dump");
    if (btnDump) {
      btnDump.addEventListener("click", async () => {
        try {
          const res = await this.ctx.invoke("sidecar_dump_replay_data");
          const zh = this.ctx.i18n.lang === "zh";
          this.ctx.showToast(
            zh ? `已导出 ${res.count} 局录像数据至：${res.path}` : `Dumped ${res.count} replays to ${res.path}`
          );
        } catch (e) {
          this.ctx.showToast(String(e));
        }
      });
    }
    window.cxlSelectStatsTab = (tabId) => this.switchTab(tabId);
  }

  _wireFilterControls() {
    const boolMap = [
      ["sf-casual", "diff_casual"],
      ["sf-normal", "diff_normal"],
      ["sf-hard", "diff_hard"],
      ["sf-brutal", "diff_brutal"],
      ["sf-bplus", "diff_brutal_plus"],
      ["sf-na", "region_na"],
      ["sf-eu", "region_eu"],
      ["sf-kr", "region_kr"],
      ["sf-cn", "region_cn"],
      ["sf-type-normal", "type_normal"],
      ["sf-type-mut", "type_mutation"],
      ["sf-wins-only", "wins_only"],
      ["sf-dual-main", "dual_main"],
      ["sf-sub15", "sub_15"],
      ["sf-over15", "over_15"],
      ["sf-all-historic", "all_historic"],
    ];
    for (const [id, key] of boolMap) {
      const el = document.getElementById(id);
      if (!el) continue;
      el.checked = !!this.filters[key];
      el.addEventListener("change", () => {
        this.filters[key] = el.checked;
        this.refresh();
      });
    }

    // Brutal+ tier selector (v35 choose_plus_range behavior: picking a tier focuses Brutal+)
    const plusSel = document.getElementById("sf-plus-range");
    if (plusSel) {
      plusSel.addEventListener("change", () => {
        this.filters.plus_range = plusSel.value;
        // Match v35: selecting a Brutal+ tier narrows to Brutal+ immediately
        for (const [cid, ckey] of [
          ["sf-casual", "diff_casual"],
          ["sf-normal", "diff_normal"],
          ["sf-hard", "diff_hard"],
          ["sf-brutal", "diff_brutal"],
        ]) {
          this.filters[ckey] = false;
          const cb = document.getElementById(cid);
          if (cb) cb.checked = false;
        }
        this.filters.diff_brutal_plus = true;
        const bp = document.getElementById("sf-bplus");
        if (bp) bp.checked = true;
        this.refresh();
      });
    }

    const moreBtn = document.getElementById("sf-more-btn");
    const extraRow = document.getElementById("stats-extra-filters");
    if (moreBtn && extraRow) {
      moreBtn.addEventListener("click", () => {
        const open = extraRow.classList.toggle("open");
        moreBtn.classList.toggle("active", open);
      });
    }

    const bindDebounced = (id, key, transform = (v) => v) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener("input", () => {
        this.filters[key] = transform(el.value);
        clearTimeout(this._debouncedTimer);
        this._debouncedTimer = setTimeout(() => this.refresh(), 180);
      });
      el.addEventListener("change", () => {
        this.filters[key] = transform(el.value);
        this.refresh();
      });
    };
    bindDebounced("sf-min-len", "min_length", (v) => Math.max(0, parseInt(v, 10) || 0));
    bindDebounced("sf-max-len", "max_length", (v) => Math.max(0, parseInt(v, 10) || 0));
    bindDebounced("sf-date-from", "date_from");
    bindDebounced("sf-date-to", "date_to");
    bindDebounced("sf-ally-name", "player");
  }

  _wireSubTabs() {
    document.querySelectorAll("#stats-subtabs .subtab-btn").forEach((btn) => {
      btn.addEventListener("click", () => this.switchTab(btn.dataset.subtab));
    });
  }

  switchTab(tabId) {
    this.activeTab = tabId;
    document.querySelectorAll("#stats-subtabs .subtab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.subtab === tabId);
    });
    document.querySelectorAll("#stats-panes .subtab-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `stats-pane-${tabId}`);
    });
    this.renderActivePane();
    if (tabId === "self_compare") this.refreshComparison();
  }

  async ensureLoaded() {
    if (this.activeTab === "self_compare") this.refreshComparison();
    if (!this.loaded && !this.loading) {
      await this.refresh();
    }
  }

  async refresh() {
    this.loading = true;
    try {
      this.data = await this.ctx.invoke("sidecar_get_statistics", { filters: this.filters });
      this.loaded = true;
      this.renderHeader();
      if (this.activeTab !== "self_compare") this.renderActivePane();
    } catch (e) {
      const host = document.getElementById("stats-pane-maps");
      const errPfx = this.ctx.i18n.lang === "zh" ? "统计加载错误：" : "Statistics error: ";
      if (host) host.innerHTML = `<div class="empty-state">${errPfx}${esc(e)}</div>`;
    } finally {
      this.loading = false;
    }
  }

  retranslate() {
    const i18n = this.ctx.i18n;
    const plusSel = document.getElementById("sf-plus-range");
    if (plusSel) {
      const prev = plusSel.value || this.filters.plus_range;
      plusSel.innerHTML = "";
      for (const val of ["Brutal+", "Brutal+ 1–3", "Brutal+ 4–6"]) {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = i18n.tr(val);
        plusSel.appendChild(opt);
      }
      plusSel.value = prev;
    }
    const allyIn = document.getElementById("sf-ally-name");
    if (allyIn) allyIn.placeholder = i18n.tr("Filter by ally player name");
    if (this.data) this.renderHeader();
    this.renderActivePane();
  }

  onFullAnalysisProgress(ev) {
    if (!this.data) return;
    this.data.full_analysis = {
      done: ev.done ?? 0,
      total: ev.total ?? 0,
      finished: !!ev.finished,
      running: !!ev.running,
    };
    if (this.activeTab === "full") {
      this.renderFullAnalysis();
    }
    if (ev.finished && !ev.running) {
      this.refresh();
    }
  }

  renderHeader() {
    const i18n = this.ctx.i18n;
    const d = this.data;
    if (!d) return;
    const gamesEl = document.getElementById("stats-games-found");
    const playersEl = document.getElementById("stats-main-players");

    const onlyPlus =
      this.filters.diff_brutal_plus &&
      !this.filters.diff_casual &&
      !this.filters.diff_normal &&
      !this.filters.diff_hard &&
      !this.filters.diff_brutal;

    if (onlyPlus) {
      const tot = d.wins_total + d.losses_total;
      const rate = tot ? `${((100 * d.wins_total) / tot).toFixed(1)}%` : "—";
      gamesEl.textContent = i18n.lang === "zh" ? `${tot} 局 · 胜率 ${rate}` : `${tot} games · ${rate} wins`;
    } else {
      gamesEl.textContent = i18n.lang === "zh" ? `对局数：${d.games_count}` : `Games found: ${d.games_count}`;
    }

    const names = this.ctx.isMasked()
      ? [i18n.lang === "zh" ? "测试玩家一" : "Player 1"]
      : (d.main_names || []);
    playersEl.textContent = names.length
      ? (i18n.lang === "zh" ? `主要玩家：${names.join(", ")}` : `Main players: ${names.join(", ")}`)
      : "";

    const plusSel = document.getElementById("sf-plus-range");
    if (plusSel && d.unknown_bplus_count > 0) {
      plusSel.title =
        i18n.lang === "zh"
          ? `有 ${d.unknown_bplus_count} 局残酷+的等级未知，仅列入残酷+总项。`
          : `${d.unknown_bplus_count} Brutal+ games have an unknown level. They appear only under Brutal+.`;
    }
  }

  renderActivePane() {
    if (this.activeTab === "self_compare") return this.renderComparison();
    if (!this.data) return;
    switch (this.activeTab) {
      case "maps":
        this.renderMaps();
        break;
      case "ally_cmd":
        this.renderCommanders("ally");
        break;
      case "my_cmd":
        this.renderCommanders("my");
        break;
      case "diff_region":
        this.renderDiffAndRegions();
        break;
      case "units":
        this.renderUnitStats();
        break;
      case "amon":
        this.renderAmonStats();
        break;
      case "full":
        this.renderFullAnalysis();
        break;
    }
  }

  _sortHeader(label, key, stateObj, alignRight = false) {
    const active = stateObj.key === key;
    const arrow = active ? (stateObj.desc ? " ▼" : " ▲") : "";
    return `<th class="sortable ${alignRight ? "num-col" : ""} ${active ? "sorted" : ""}" data-sort="${esc(key)}">${esc(label)}${arrow}</th>`;
  }

  _toggleSort(stateObj, key, defaultDesc = true) {
    if (stateObj.key === key) {
      stateObj.desc = !stateObj.desc;
    } else {
      stateObj.key = key;
      stateObj.desc = defaultDesc;
    }
  }

  // This pane follows the ally index, independently of the statistics filters.
  onAllyIndexUpdated() {
    if (this.activeTab === "self_compare") this.refreshComparison();
  }

  async refreshComparison() {
    const request = ++this.comparisonRequest;
    try {
      const rows = await this.ctx.invoke("sidecar_get_self_comparison");
      if (request !== this.comparisonRequest) return;
      this.comparisonRows = rows.map((r) => ({
        ...r,
        difference: r.kill_share != null && r.ally_kill_share != null ? r.kill_share - r.ally_kill_share : null,
        ratio: r.epm != null && r.epm_norm > 0 ? r.epm / r.epm_norm : null,
      }));
      if (this.activeTab === "self_compare") this.renderComparison();
    } catch (e) {
      if (request !== this.comparisonRequest) return;
      this.comparisonRows = null;
      const host = document.getElementById("stats-pane-self_compare");
      const prefix = this.ctx.i18n.lang === "zh" ? "统计加载错误：" : "Statistics error: ";
      host.innerHTML = `<div class="empty-state">${prefix}${esc(e)}</div>`;
    }
  }

  renderComparison() {
    const host = document.getElementById("stats-pane-self_compare");
    const { i18n } = this.ctx;
    const zh = i18n.lang === "zh";
    if (!this.comparisonRows?.length) {
      const label = this.comparisonRows ? "No matching games" : "Loading replays…";
      host.innerHTML = `<div class="empty-state">${esc(i18n.tr(label))}</div>`;
      return;
    }
    const sort = this.comparisonSort;
    const rows = [...this.comparisonRows];
    rows.sort((a, b) => {
      const x = a[sort.key], y = b[sort.key];
      if (x == null || y == null) return Number(x == null) - Number(y == null);
      const cmp = sort.key === "commander" ? labelOrder[i18n.lang].compare(i18n.term(x), i18n.term(y)) : x - y;
      return sort.desc ? -cmp : cmp;
    });
    const pct = (v) => Math.round(100 * v) + "%";
    const gap = (v) => {
      const points = Math.round(Math.abs(v) * 100);
      return points ? (v < 0 ? "−" : "+") + points : "0";
    };
    const cell = (v, format = fmtInt) => `<td class="num-col num">${v == null ? "–" : format(v)}</td>`;
    const header = (key, label, span = 1) => {
      const active = sort.key === key;
      const order = active ? (sort.desc ? "descending" : "ascending") : "none";
      return `<th scope="col" rowspan="${span}" data-sort="${key}" aria-sort="${order}"
        class="sortable ${key === "commander" ? "" : "num-col"} ${active ? "sorted" : ""}">
        <button type="button">${esc(label)}</button></th>`;
    };
    const you = zh ? "你" : "You";
    const top = host.querySelector(".stats-table-scroll")?.scrollTop || 0;
    host.innerHTML = `
      <div class="stats-table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              ${header("commander", i18n.tr("Commander"), 2)}
              ${header("games", zh ? "局数" : "Games", 2)}
              <th scope="colgroup" colspan="3">${esc(i18n.tr("Kill share"))}</th>
              <th scope="colgroup" colspan="3">${esc(i18n.tr("Effective APM"))}</th>
            </tr>
            <tr>
              ${header("kill_share", you)}
              ${header("ally_kill_share", i18n.tr("Allies, same commander"))}
              ${header("difference", i18n.tr("Diff. (pp)"))}
              ${header("epm", you)}
              ${header("epm_norm", i18n.tr("Typical for commander"))}
              ${header("ratio", i18n.tr("Ratio"))}
            </tr>
          </thead>
          <tbody>${rows.map((r) => `
            <tr data-cmd="${esc(r.commander)}">
              <td>${esc(i18n.term(r.commander))}</td>${cell(r.games)}
              ${cell(r.kill_share, pct)}${cell(r.ally_kill_share, pct)}${cell(r.difference, gap)}
              ${cell(r.epm)}${cell(r.epm_norm)}${cell(r.ratio, pct)}
            </tr>`).join("")}</tbody>
        </table>
        <div class="table-footnote">${esc(i18n.tr("My performance note"))}</div>
      </div>`;
    host.querySelector(".stats-table-scroll").scrollTop = top;
    host.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        this._toggleSort(sort, key, key !== "commander");
        this.renderComparison();
        host.querySelector(`th[data-sort="${key}"] button`).focus({ preventScroll: true });
      });
    });
  }

  // 1. MAPS SUB-TAB
  renderMaps() {
    const i18n = this.ctx.i18n;
    const host = document.getElementById("stats-pane-maps");
    const rows = [...(this.data.maps || [])];
    const { key, desc } = this.mapSort;
    rows.sort((a, b) => {
      let va = a[key];
      let vb = b[key];
      if (key === "map_name") {
        const cmp = labelOrder[i18n.lang].compare(i18n.mapName(va), i18n.mapName(vb));
        return desc ? -cmp : cmp;
      }
      va = va == null ? (desc ? -1 : 1e12) : Number(va);
      vb = vb == null ? (desc ? -1 : 1e12) : Number(vb);
      return desc ? vb - va : va - vb;
    });

    if (!rows.some((r) => r.map_name === this.selectedMap)) {
      this.selectedMap = rows[0]?.map_name || "";
    }

    const p2Color = getComputedStyle(document.documentElement).getPropertyValue("--p2").trim() || "#FFFF00";

    const trHtml = rows
      .map((m) => {
        const sel = m.map_name === this.selectedMap ? "selected" : "";
        const pct = Math.round(m.winrate * 100);
        const barColor = m.winrate < 0.5 ? "var(--bad)" : m.winrate >= 0.8 ? p2Color : "var(--sub)";
        const bonusTxt = m.bonus > 0 ? `${Math.round(m.bonus * 100)}%` : "—";
        const fastTip =
          m.fastest_time != null && m.fastest_time > 0 && m.fastest_time < 1
            ? ` title="${esc(i18n.lang === "zh" ? `录像事件时长：${m.fastest_time.toFixed(4)} 秒` : `Replay event time: ${m.fastest_time.toFixed(4)} s`)}"`
            : "";
        return `
          <tr class="st-row ${sel}" data-map="${esc(m.map_name)}">
            <td class="cell-ellipsis" title="${esc(i18n.mapName(m.map_name))}">${esc(i18n.mapName(m.map_name))}</td>
            <td class="num-col num">${m.total}</td>
            <td class="rate-cell" title="${esc(i18n.tr("Wins"))} ${m.wins} · ${esc(i18n.tr("Losses"))} ${m.losses}">
              <div class="rate-wrap">
                <div class="rate-bar"><div style="width:${pct}%;background:${barColor}"></div></div>
                <span class="num">${pct}% ${m.wins}–${m.losses}</span>
              </div>
            </td>
            <td class="num-col num">${esc(i18n.formatDuration(m.average_victory_time))}</td>
            <td class="num-col num"${fastTip}>${esc(i18n.formatDuration(m.fastest_time))}</td>
            <td class="num-col num">${(m.frequency * 100).toFixed(1)}%</td>
            <td class="num-col num">${bonusTxt}</td>
          </tr>
        `;
      })
      .join("");

    host.innerHTML = `
      <div class="stats-split">
        <div class="stats-table-scroll">
          ${
            rows.length
              ? `<table class="data-table">
                  <thead><tr>
                    ${this._sortHeader(i18n.tr("Map"), "map_name", this.mapSort)}
                    ${this._sortHeader(i18n.tr("Games"), "total", this.mapSort, true)}
                    ${this._sortHeader(i18n.tr("Win rate"), "winrate", this.mapSort)}
                    ${this._sortHeader(i18n.tr("Average"), "average_victory_time", this.mapSort, true)}
                    ${this._sortHeader(i18n.tr("Fastest"), "fastest_time", this.mapSort, true)}
                    ${this._sortHeader(i18n.tr("Share"), "frequency", this.mapSort, true)}
                    ${this._sortHeader(i18n.tr("Bonus"), "bonus", this.mapSort, true)}
                  </tr></thead>
                  <tbody>${trHtml}</tbody>
                </table>`
              : `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`
          }
        </div>
        <aside class="stats-inspector" id="stats-map-inspector"></aside>
      </div>
    `;

    host.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const k = th.dataset.sort;
        this._toggleSort(this.mapSort, k, k !== "map_name" && k !== "fastest_time" && k !== "average_victory_time");
        this.renderMaps();
      });
    });

    host.querySelectorAll("tr.st-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        this.selectedMap = tr.dataset.map;
        host.querySelectorAll("tr.st-row").forEach((r) => r.classList.toggle("selected", r.dataset.map === this.selectedMap));
        this._renderMapInspector();
      });
    });

    this._renderMapInspector();
  }

  _renderMapInspector() {
    const i18n = this.ctx.i18n;
    const panel = document.getElementById("stats-map-inspector");
    if (!panel) return;
    const m = (this.data.maps || []).find((x) => x.map_name === this.selectedMap);
    if (!m) {
      panel.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`;
      return;
    }

    const mapImg = `assets/maps/${encodeURIComponent(m.map_name)}.jpg`;
    const mask = this.ctx.isMasked();
    const pname = (p, idx) =>
      mask ? (i18n.lang === "zh" ? (idx === 0 ? "测试玩家一" : "测试玩家二") : idx === 0 ? "Player 1" : "Player 2") : p.name || "—";

    const renderFastPlayer = (p, idx) => {
      const mList = (p.masteries || [])
        .map((v, i) => {
          const zero = v === 0 ? " zero" : "";
          const mname = i18n.term((p.mastery_names || [])[i] || `#${i + 1}`);
          return `<li class="${zero}"><span class="mp num">${v}</span><span>${esc(mname)}</span></li>`;
        })
        .join("");
      const apmText = i18n.lang === "zh" ? `每分钟操作数：${p.apm ?? 0}` : `${p.apm ?? 0} APM`;
      return `
        <div class="fast-player">
          <div class="fast-player-name">${esc(pname(p, idx))} (${esc(i18n.term(p.commander))})</div>
          <div class="fast-player-prestige">${esc(i18n.term(p.prestige_name))} (P${p.prestige ?? 0}) · <span class="num">${esc(apmText)}</span></div>
          ${mList ? `<ul class="fast-masteries">${mList}</ul>` : ""}
        </div>
      `;
    };

    const f = m.fastest;
    const dateFmt = f && f.date ? `${f.date.slice(0, 10).replace(/:/g, "-")} ${f.date.slice(11, 16)}` : "";
    const fastBlock = f
      ? `
        <div class="detail-section">
          <div class="detail-section-title">${esc(i18n.tr("Fastest run"))}</div>
          <div class="fast-meta num">${esc(i18n.formatDuration(f.length))} · ${esc(i18n.enemyLabel(f.enemy_race))}</div>
          <div class="fast-meta-sub num">${esc(i18n.difficultyText(f.difficulty))} · ${esc(dateFmt)}</div>
          ${renderFastPlayer(f.p1, 0)}
          ${renderFastPlayer(f.p2, 1)}
          <div class="fast-actions">
            <button id="stats-fast-find" class="btn">${esc(i18n.tr("Find file"))}</button>
            <button id="stats-fast-overlay" class="btn primary">${esc(i18n.tr("Show overlay"))}</button>
          </div>
        </div>
      `
      : `<div class="detail-section"><div class="detail-section-title">${esc(i18n.tr("Fastest run"))}</div><div class="field-hint">${esc(i18n.tr("No winning replay"))}</div></div>`;

    panel.innerHTML = `
      <div class="map-banner-card">
        <img src="${mapImg}" alt="" onerror="this.style.display='none'" />
        <div class="map-banner-shade"></div>
        <div class="map-banner-title">${esc(i18n.mapName(m.map_name))}</div>
      </div>
      <div class="stats-inspector-scroll">
        <div class="detail-section">
          <div class="detail-section-title">${esc(i18n.tr("Record"))}</div>
          <div class="num">${esc(i18n.tr("Games"))} <strong>${m.total}</strong> · ${esc(i18n.tr("Wins"))} <strong>${m.wins}</strong> · ${esc(i18n.tr("Losses"))} <strong>${m.losses}</strong></div>
        </div>
        ${fastBlock}
      </div>
    `;

    if (f) {
      const btnFind = document.getElementById("stats-fast-find");
      if (btnFind) btnFind.addEventListener("click", () => this.ctx.revealFile(f.file));
      const btnOv = document.getElementById("stats-fast-overlay");
      if (btnOv) {
        btnOv.addEventListener("click", () => {
          if (f.hash) this.ctx.showOverlayByHash(f.hash);
          else this.ctx.showOverlayByFile(f.file);
        });
      }
    }
  }

  // 2 & 3. MY / ALLIED COMMANDERS SUB-TABS
  renderCommanders(side) {
    const i18n = this.ctx.i18n;
    const isAlly = side === "ally";
    const host = document.getElementById(isAlly ? "stats-pane-ally_cmd" : "stats-pane-my_cmd");
    const bucket = isAlly ? this.data.ally_commanders : this.data.my_commanders;
    const sortObj = isAlly ? this.allyCmdSort : this.myCmdSort;
    const rows = [...((bucket && bucket.rows) || [])];
    const sum = bucket && bucket.summary;

    rows.sort((a, b) => {
      let va = a[sortObj.key];
      let vb = b[sortObj.key];
      if (sortObj.key === "commander") {
        const cmp = labelOrder[i18n.lang].compare(i18n.term(va), i18n.term(vb));
        return sortObj.desc ? -cmp : cmp;
      }
      return sortObj.desc ? Number(vb) - Number(va) : Number(va) - Number(vb);
    });

    let selected = isAlly ? this.selectedAllyCmd : this.selectedMyCmd;
    if (!rows.some((r) => r.commander === selected)) {
      selected = rows[0]?.commander || "";
      if (isAlly) this.selectedAllyCmd = selected;
      else this.selectedMyCmd = selected;
    }

    const rowHtml = rows
      .map((r) => {
        const sel = r.commander === selected ? "selected" : "";
        const kills = r.kill_fraction > 0 ? `${Math.round(r.kill_fraction * 100)}%` : "–";
        return `
          <tr class="st-row ${sel}" data-cmd="${esc(r.commander)}">
            <td>${esc(i18n.term(r.commander))}</td>
            <td class="num-col num">${(r.frequency * 100).toFixed(1)}%</td>
            <td class="num-col num">${r.wins}</td>
            <td class="num-col num">${r.losses}</td>
            <td class="num-col num">${Math.round(r.winrate * 100)}%</td>
            <td class="num-col num">${Math.round(r.median_apm)}</td>
            <td class="num-col num">${kills}</td>
          </tr>
        `;
      })
      .join("");

    const sumRow = sum
      ? `<tr class="sum-row">
          <td>Σ</td>
          <td class="num-col num">${Math.round(sum.frequency * 100)}%</td>
          <td class="num-col num">${sum.wins}</td>
          <td class="num-col num">${sum.losses}</td>
          <td class="num-col num">${Math.round(sum.winrate * 100)}%</td>
          <td class="num-col num">${Math.round(sum.median_apm)}</td>
          <td class="num-col num">${sum.kill_fraction > 0 ? `${Math.round(sum.kill_fraction * 100)}%` : "–"}</td>
        </tr>`
      : "";

    host.innerHTML = `
      <div class="stats-split">
        <div class="stats-table-scroll">
          ${
            rows.length
              ? `<table class="data-table">
                  <thead><tr>
                    ${this._sortHeader(i18n.tr(isAlly ? "Allied commander" : "Commander"), "commander", sortObj)}
                    ${this._sortHeader(i18n.tr("Freq"), "frequency", sortObj, true)}
                    ${this._sortHeader(i18n.tr("Wins"), "wins", sortObj, true)}
                    ${this._sortHeader(i18n.tr("Losses"), "losses", sortObj, true)}
                    ${this._sortHeader(i18n.tr("Win%"), "winrate", sortObj, true)}
                    ${this._sortHeader(i18n.tr("APM"), "median_apm", sortObj, true)}
                    ${this._sortHeader(i18n.tr("Kills"), "kill_fraction", sortObj, true)}
                  </tr></thead>
                  <tbody>${rowHtml}${sumRow}</tbody>
                </table>
                ${isAlly ? `<div class="table-footnote">${esc(i18n.tr("Ally freq note"))}</div>` : ""}`
              : `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`
          }
        </div>
        <aside class="stats-inspector" id="stats-cmd-inspector-${side}"></aside>
      </div>
    `;

    host.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const k = th.dataset.sort;
        this._toggleSort(sortObj, k, k !== "commander");
        this.renderCommanders(side);
      });
    });
    host.querySelectorAll("tr.st-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        const c = tr.dataset.cmd;
        if (isAlly) this.selectedAllyCmd = c;
        else this.selectedMyCmd = c;
        host.querySelectorAll("tr.st-row").forEach((r) => r.classList.toggle("selected", r.dataset.cmd === c));
        this._renderCommanderInspector(side, rows.find((x) => x.commander === c));
      });
    });

    this._renderCommanderInspector(side, rows.find((x) => x.commander === selected));
  }

  _renderCommanderInspector(side, row) {
    const i18n = this.ctx.i18n;
    const panel = document.getElementById(`stats-cmd-inspector-${side}`);
    if (!panel) return;
    if (!row) {
      panel.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`;
      return;
    }

    const portrait = `assets/Commanders/${encodeURIComponent(artName(row.commander))}.png`;
    const mHtml = (row.masteries || [])
      .map((m, idx) => {
        const pct = Math.round(m.pct * 100);
        const sep = idx > 0 && idx % 2 === 0 ? " pair-gap" : "";
        return `
          <div class="pop-row${sep}">
            <span class="pop-pct num">${pct}%</span>
            <div class="pop-bar"><div style="width:${pct}%"></div></div>
            <span class="pop-name">${esc(i18n.term(m.name))}</span>
          </div>
        `;
      })
      .join("");

    const pHtml = (row.prestiges || [])
      .map((p) => {
        const pct = Math.round(p.pct * 100);
        return `
          <div class="pop-row">
            <span class="pop-pct num">${pct}%</span>
            <div class="pop-bar"><div style="width:${pct}%"></div></div>
            <span class="pop-name">(P${p.index}) ${esc(i18n.term(p.name))}</span>
          </div>
        `;
      })
      .join("");

    panel.innerHTML = `
      <div class="map-banner-card cmd-banner-card">
        <img src="${portrait}" alt="" onerror="this.style.display='none'" />
        <div class="map-banner-shade"></div>
        <div class="map-banner-title">${esc(i18n.term(row.commander))}</div>
      </div>
      <div class="stats-inspector-scroll">
        <div class="detail-section cmd-kpi-row num">
          <span>${esc(i18n.tr("Frequency"))}: <strong>${(row.frequency * 100).toFixed(1)}%</strong></span>
          <span>${esc(i18n.tr("Median APM"))}: <strong>${Math.round(row.median_apm)}</strong></span>
        </div>
        <div class="detail-section">
          <div class="detail-section-title">${esc(i18n.tr("Mastery popularity"))}</div>
          ${mHtml}
        </div>
        <div class="detail-section">
          <div class="detail-section-title" title="${esc(i18n.tr("Prestige popularity note"))}">${esc(i18n.tr("Prestige popularity"))}</div>
          ${pHtml}
          <div class="field-hint" style="margin-top:6px">${esc(i18n.tr("Prestige popularity note"))}</div>
        </div>
      </div>
    `;
  }

  // 4. DIFFICULTY & REGIONS SUB-TAB
  renderDiffAndRegions() {
    const i18n = this.ctx.i18n;
    const host = document.getElementById("stats-pane-diff_region");
    const diffs = this.data.difficulties || [];
    const dsum = this.data.difficulty_summary || {};
    const mixed = Number(this.data.mixed_difficulty_games) || 0;
    const mixedNote = i18n.lang === "zh"
      ? `另有 ${mixed} 局混合难度对局未列入此表。`
      : `This table excludes ${mixed} mixed-difficulty ${mixed === 1 ? "game" : "games"}.`;
    const regions = this.data.regions || [];

    const diffRows = diffs
      .map(
        (d) => `
        <tr>
          <td>${esc(i18n.difficultyText(d.label))}</td>
          <td class="num-col num">${d.wins}</td>
          <td class="num-col num">${d.losses}</td>
          <td class="num-col num">${Math.round(d.winrate * 100)}%</td>
        </tr>
      `
      )
      .join("");
    const diffSumRow = `
      <tr class="sum-row">
        <td>Σ</td>
        <td class="num-col num">${dsum.wins ?? 0}</td>
        <td class="num-col num">${dsum.losses ?? 0}</td>
        <td class="num-col num">${dsum.winrate != null ? `${Math.round(dsum.winrate * 100)}%` : "—"}</td>
      </tr>
    `;

    const regRows = regions
      .map((r) => {
        const prestTip = (r.prestiges_detail || [])
          .map((x) => `${i18n.term(x.commander)}: ${x.count}`)
          .join("\n");
        const maxComTip = (r.max_com || []).map((c) => i18n.term(c)).join("\n");
        const maxComText =
          r.max_com_count < 4
            ? (r.max_com || []).map((c) => i18n.term(c)).join(", ") || "—"
            : `${r.max_com_count}/18`;
        return `
          <tr>
            <td>${esc(i18n.tr(r.region))}</td>
            <td class="num-col num">${Math.round(r.frequency * 100)}%</td>
            <td class="num-col num">${r.wins}</td>
            <td class="num-col num">${r.losses}</td>
            <td class="num-col num">${Math.round(r.winrate * 100)}%</td>
            <td class="num-col num">${r.max_asc}</td>
            <td class="num-col num" title="${esc(prestTip)}">${r.prestiges_total}/${r.prestiges_max}</td>
            <td class="num-col" title="${esc(maxComTip)}">${esc(maxComText)}</td>
          </tr>
        `;
      })
      .join("");

    host.innerHTML = `
      <div class="scroll-body stats-dr-grid">
        <div class="stats-card">
          <h3 class="stats-card-title">${esc(i18n.tr("Region"))}</h3>
          ${
            regions.length
              ? `<table class="data-table compact">
                  <thead><tr>
                    <th>${esc(i18n.tr("Region"))}</th>
                    <th class="num-col">${esc(i18n.tr("Frequency"))}</th>
                    <th class="num-col">${esc(i18n.tr("Wins"))}</th>
                    <th class="num-col">${esc(i18n.tr("Losses"))}</th>
                    <th class="num-col">${esc(i18n.tr("Winrate"))}</th>
                    <th class="num-col">${esc(i18n.tr("Ascension level"))}</th>
                    <th class="num-col">${esc(i18n.tr("Prestiges unlocked"))}</th>
                    <th class="num-col">${esc(i18n.tr("Maxed commanders"))}</th>
                  </tr></thead>
                  <tbody>${regRows}</tbody>
                </table>`
              : `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`
          }
        </div>
        <div class="stats-card">
          <h3 class="stats-card-title">${esc(i18n.tr("Difficulty"))}</h3>
          ${
            diffs.length
              ? `<table class="data-table compact">
                  <thead><tr>
                    <th>${esc(i18n.tr("Difficulty"))}</th>
                    <th class="num-col">${esc(i18n.tr("Wins"))}</th>
                    <th class="num-col">${esc(i18n.tr("Losses"))}</th>
                    <th class="num-col">${esc(i18n.tr("Winrate"))}</th>
                  </tr></thead>
                  <tbody>${diffRows}${diffSumRow}</tbody>
                </table>`
              : `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`
          }
          ${mixed > 0 ? `<div class="table-footnote">${esc(mixedNote)}</div>` : ""}
        </div>
      </div>
    `;
  }

  // 5. UNIT STATS SUB-TAB
  renderUnitStats() {
    const i18n = this.ctx.i18n;
    const host = document.getElementById("stats-pane-units");
    const units = this.data.units;
    if (!units || (!Object.keys(units.main || {}).length && !Object.keys(units.ally || {}).length)) {
      host.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`;
      return;
    }

    const byName = (a, b) => labelOrder[i18n.lang].compare(i18n.term(a), i18n.term(b));
    const mainCmds = Object.keys(units.main || {}).sort(byName);
    const allyCmds = Object.keys(units.ally || {}).sort(byName);
    if (!this.unitCommander || !((units[this.unitSide] || {})[this.unitCommander])) {
      if (mainCmds.length) {
        this.unitSide = "main";
        this.unitCommander = mainCmds[0];
      } else if (allyCmds.length) {
        this.unitSide = "ally";
        this.unitCommander = allyCmds[0];
      }
    }

    const sideButtons = (side, cmds) =>
      cmds
        .map((c) => {
          const act = this.unitSide === side && this.unitCommander === c ? " active" : "";
          return `<button type="button" class="unit-cmd-btn${act}" data-side="${side}" data-cmd="${esc(c)}">${esc(i18n.term(c))}</button>`;
        })
        .join("");

    const bucket = (units[this.unitSide] || {})[this.unitCommander];
    const rows = bucket ? [...(bucket.rows || [])] : [];
    const { key, desc } = this.unitSort;
    rows.sort((a, b) => {
      if (key === "unit") {
        const cmp = labelOrder[i18n.lang].compare(i18n.term(a.unit), i18n.term(b.unit));
        return desc ? -cmp : cmp;
      }
      const va = typeof a[key] === "number" ? a[key] : -1;
      const vb = typeof b[key] === "number" ? b[key] : -1;
      return desc ? vb - va : va - vb;
    });

    const trs = rows
      .map(
        (u) => `
        <tr>
          <td>${esc(i18n.term(u.unit))}</td>
          <td class="num-col num">${esc(fmtInt(u.created))}</td>
          <td class="num-col num">${u.made > 0 ? `${Math.round(u.made * 100)}%` : "-"}</td>
          <td class="num-col num">${esc(fmtInt(u.lost))}</td>
          <td class="num-col num">${u.lost_percent != null ? `${Math.round(u.lost_percent * 100)}%` : "-"}</td>
          <td class="num-col num">${esc(fmtInt(u.kills))}</td>
          <td class="num-col num">${u.kd != null ? Number(u.kd).toFixed(1) : "-"}</td>
          <td class="num-col num">${((u.kill_percentage || 0) * 100).toFixed(1)}%</td>
        </tr>
      `
      )
      .join("");

    const s = bucket && bucket.summary;
    const sumLabel =
      i18n.lang === "zh" ? `Σ（${bucket?.count ?? 0} 局）` : `Σ (${bucket?.count ?? 0} games)`;
    const sumTr = s
      ? `<tr class="sum-row">
          <td>${esc(sumLabel)}</td>
          <td class="num-col num">${esc(fmtInt(s.created))}</td>
          <td class="num-col num">100%</td>
          <td class="num-col num">${esc(fmtInt(s.lost))}</td>
          <td class="num-col num">${s.lost_percent != null ? `${Math.round(s.lost_percent * 100)}%` : "-"}</td>
          <td class="num-col num">${esc(fmtInt(s.kills))}</td>
          <td class="num-col num">${s.kd != null ? Number(s.kd).toFixed(1) : "-"}</td>
          <td class="num-col num">100.0%</td>
        </tr>`
      : "";

    const sideTitle = i18n.tr(this.unitSide === "main" ? "Main" : "Ally");
    const tableTitle =
      i18n.lang === "zh"
        ? `单位统计（${sideTitle}）– ${i18n.term(this.unitCommander)}`
        : `Unit stats (${sideTitle}) – ${this.unitCommander}`;

    host.innerHTML = `
      <div class="units-layout">
        <div class="units-cmd-picker">
          <div class="units-cmd-col">
            <div class="units-col-head">${esc(i18n.tr("Main"))}</div>
            ${sideButtons("main", mainCmds)}
          </div>
          <div class="units-cmd-col">
            <div class="units-col-head">${esc(i18n.tr("Ally"))}</div>
            ${sideButtons("ally", allyCmds)}
          </div>
        </div>
        <div class="units-table-panel">
          <div class="units-table-title">${esc(tableTitle)}</div>
          <div class="stats-table-scroll">
            <table class="data-table compact">
              <thead><tr>
                ${this._sortHeader(i18n.tr("Unit"), "unit", this.unitSort)}
                ${this._sortHeader(i18n.tr("Created"), "created", this.unitSort, true)}
                ${this._sortHeader(i18n.tr("Freq"), "made", this.unitSort, true)}
                ${this._sortHeader(i18n.tr("Lost"), "lost", this.unitSort, true)}
                ${this._sortHeader(i18n.tr("Lost%"), "lost_percent", this.unitSort, true)}
                ${this._sortHeader(i18n.tr("Kills"), "kills", this.unitSort, true)}
                ${this._sortHeader(i18n.tr("K/D"), "kd", this.unitSort, true)}
                ${this._sortHeader(i18n.tr("Kills%"), "kill_percentage", this.unitSort, true)}
              </tr></thead>
              <tbody>${trs}${sumTr}</tbody>
            </table>
          </div>
          <div class="table-footnote">${esc(i18n.tr("Mind control note"))}</div>
        </div>
      </div>
    `;

    host.querySelectorAll(".unit-cmd-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.unitSide = btn.dataset.side;
        this.unitCommander = btn.dataset.cmd;
        this.renderUnitStats();
      });
    });
    host.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const k = th.dataset.sort;
        this._toggleSort(this.unitSort, k, k !== "unit");
        this.renderUnitStats();
      });
    });
  }

  // 6. AMON STATS SUB-TAB
  renderAmonStats() {
    const i18n = this.ctx.i18n;
    const host = document.getElementById("stats-pane-amon");
    const amon = this.data.units && this.data.units.amon;
    if (!amon) {
      host.innerHTML = `<div class="empty-state">${esc(i18n.tr("No matching games"))}</div>`;
      return;
    }

    const q = this.amonSearch.trim().toLowerCase();
    const rows = (amon.rows || []).filter((u) => {
      if (!q) return true;
      const hay = `${u.unit} ${i18n.term(u.unit)}`.toLowerCase();
      return hay.includes(q);
    });

    const { key, desc } = this.amonSort;
    rows.sort((a, b) => {
      if (key === "unit") {
        const cmp = labelOrder[i18n.lang].compare(i18n.term(a.unit), i18n.term(b.unit));
        return desc ? -cmp : cmp;
      }
      const va = typeof a[key] === "number" ? a[key] : 1e12;
      const vb = typeof b[key] === "number" ? b[key] : 1e12;
      return desc ? vb - va : va - vb;
    });

    const s = amon.summary;
    const sumTr = s
      ? `<tr class="sum-row">
          <td>${esc(i18n.tr("Total"))}</td>
          <td class="num-col num">${esc(fmtInt(s.created))}</td>
          <td class="num-col num">${esc(fmtInt(s.lost))}</td>
          <td class="num-col num">${esc(fmtInt(s.kills))}</td>
          <td class="num-col num">${typeof s.kd === "number" ? s.kd.toFixed(1) : esc(s.kd)}</td>
        </tr>`
      : "";

    const trs = rows
      .map(
        (u) => `
        <tr>
          <td>${esc(i18n.term(u.unit))}</td>
          <td class="num-col num">${esc(fmtInt(u.created))}</td>
          <td class="num-col num">${esc(fmtInt(u.lost))}</td>
          <td class="num-col num">${esc(fmtInt(u.kills))}</td>
          <td class="num-col num">${typeof u.kd === "number" ? u.kd.toFixed(1) : esc(u.kd)}</td>
        </tr>
      `
      )
      .join("");

    // Keep search input focus across re-renders if already mounted
    let searchEl = document.getElementById("amon-search-input");
    if (!searchEl) {
      host.innerHTML = `
        <div class="amon-toolbar">
          <input id="amon-search-input" class="search-input" type="search" value="${esc(this.amonSearch)}" placeholder="${esc(i18n.tr("Search for units"))}" />
          <span id="amon-count" class="shown-count num"></span>
        </div>
        <div class="stats-table-scroll" id="amon-table-host"></div>
      `;
      searchEl = document.getElementById("amon-search-input");
      searchEl.addEventListener("input", (e) => {
        this.amonSearch = e.target.value;
        this._renderAmonTableOnly();
      });
    } else {
      searchEl.placeholder = i18n.tr("Search for units");
    }
    this._renderAmonTableOnly(sumTr, trs, rows.length);
  }

  _renderAmonTableOnly(preSum, preTrs, preCount) {
    const i18n = this.ctx.i18n;
    const amon = this.data?.units?.amon;
    const tableHost = document.getElementById("amon-table-host");
    const countEl = document.getElementById("amon-count");
    if (!tableHost || !amon) return;

    let sumTr = preSum;
    let trs = preTrs;
    let count = preCount;
    if (sumTr === undefined) {
      const q = this.amonSearch.trim().toLowerCase();
      const rows = (amon.rows || []).filter((u) => {
        if (!q) return true;
        return `${u.unit} ${i18n.term(u.unit)}`.toLowerCase().includes(q);
      });
      const { key, desc } = this.amonSort;
      rows.sort((a, b) => {
        if (key === "unit") {
          const cmp = labelOrder[i18n.lang].compare(i18n.term(a.unit), i18n.term(b.unit));
          return desc ? -cmp : cmp;
        }
        const va = typeof a[key] === "number" ? a[key] : 1e12;
        const vb = typeof b[key] === "number" ? b[key] : 1e12;
        return desc ? vb - va : va - vb;
      });
      const s = amon.summary;
      sumTr = s
        ? `<tr class="sum-row">
            <td>${esc(i18n.tr("Total"))}</td>
            <td class="num-col num">${esc(fmtInt(s.created))}</td>
            <td class="num-col num">${esc(fmtInt(s.lost))}</td>
            <td class="num-col num">${esc(fmtInt(s.kills))}</td>
            <td class="num-col num">${typeof s.kd === "number" ? s.kd.toFixed(1) : esc(s.kd)}</td>
          </tr>`
        : "";
      trs = rows
        .map(
          (u) => `
          <tr>
            <td>${esc(i18n.term(u.unit))}</td>
            <td class="num-col num">${esc(fmtInt(u.created))}</td>
            <td class="num-col num">${esc(fmtInt(u.lost))}</td>
            <td class="num-col num">${esc(fmtInt(u.kills))}</td>
            <td class="num-col num">${typeof u.kd === "number" ? u.kd.toFixed(1) : esc(u.kd)}</td>
          </tr>
        `
        )
        .join("");
      count = rows.length;
    }

    if (countEl) {
      countEl.textContent = i18n.lang === "zh" ? `${count} 种单位` : `${count} units`;
    }
    tableHost.innerHTML = `
      <table class="data-table compact">
        <thead><tr>
          ${this._sortHeader(i18n.tr("Name"), "unit", this.amonSort)}
          ${this._sortHeader(i18n.tr("Created"), "created", this.amonSort, true)}
          ${this._sortHeader(i18n.tr("Lost"), "lost", this.amonSort, true)}
          ${this._sortHeader(i18n.tr("Kills"), "kills", this.amonSort, true)}
          ${this._sortHeader(i18n.tr("K/D"), "kd", this.amonSort, true)}
        </tr></thead>
        <tbody>${sumTr}${trs}</tbody>
      </table>
    `;
    tableHost.querySelectorAll("th.sortable").forEach((th) => {
      th.addEventListener("click", () => {
        const k = th.dataset.sort;
        this._toggleSort(this.amonSort, k, k !== "unit");
        this._renderAmonTableOnly();
      });
    });
  }

  // 7. FULL ANALYSIS SUB-TAB
  renderFullAnalysis() {
    const i18n = this.ctx.i18n;
    const host = document.getElementById("stats-pane-full");
    const fa = (this.data && this.data.full_analysis) || { done: 0, total: 0, finished: false, running: false };
    const pct = fa.total > 0 ? Math.round((100 * fa.done) / fa.total) : 0;
    const statusText = fa.running
      ? (i18n.lang === "zh" ? `正在分析… ${fa.done}/${fa.total} (${pct}%)` : `Running... ${fa.done}/${fa.total} (${pct}%)`)
      : fa.finished
      ? (i18n.lang === "zh" ? `完整分析已完成！${fa.done}/${fa.total} | 100%` : `Full analysis completed! ${fa.done}/${fa.total} | 100%`)
      : (i18n.lang === "zh" ? `已完成 ${fa.done}/${fa.total}（${pct}%）` : `${fa.done}/${fa.total} analyzed (${pct}%)`);

    const atStart = !!this.ctx.getSettings().full_analysis_atstart;
    host.innerHTML = `
      <div class="scroll-body">
        <div class="stats-card" style="max-width:680px">
          <h3 class="stats-card-title">${esc(i18n.tr("Full analysis"))}</h3>
          <p class="field-hint" style="margin:0 0 12px">${esc(i18n.tr("Full analysis desc"))}</p>
          <div class="fa-progress-track"><div class="fa-progress-fill" style="width:${pct}%"></div></div>
          <div class="num" style="margin:8px 0 12px">${esc(statusText)}</div>
          <div class="field-row">
            <button id="fa-btn-run" class="btn primary" ${fa.running || fa.finished ? "disabled" : ""}>${esc(i18n.tr("Run"))}</button>
            <button id="fa-btn-pause" class="btn" ${!fa.running ? "disabled" : ""}>${esc(i18n.tr("Pause"))}</button>
            <label class="check-label" style="margin-left:10px">
              <input id="fa-chk-start" type="checkbox" ${atStart ? "checked" : ""} />
              <span>${esc(i18n.tr("Continue full analysis at start"))}</span>
            </label>
          </div>
        </div>
      </div>
    `;

    const runBtn = document.getElementById("fa-btn-run");
    const pauseBtn = document.getElementById("fa-btn-pause");
    const startChk = document.getElementById("fa-chk-start");
    if (runBtn) {
      runBtn.addEventListener("click", async () => {
        const res = await this.ctx.invoke("sidecar_full_analysis", { action: "start" }).catch((e) => {
          this.ctx.showToast(String(e));
          return null;
        });
        if (res) this.onFullAnalysisProgress(res);
      });
    }
    if (pauseBtn) {
      pauseBtn.addEventListener("click", async () => {
        const res = await this.ctx.invoke("sidecar_full_analysis", { action: "pause" }).catch(() => null);
        if (res) this.onFullAnalysisProgress(res);
      });
    }
    if (startChk) {
      startChk.addEventListener("change", (e) => {
        this.ctx.saveSettingsPatch({ full_analysis_atstart: e.target.checked });
      });
    }
  }
}
