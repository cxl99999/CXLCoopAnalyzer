// P2-M5 Links & Maintenance Page Controller — 5 community/project links with icons,
// About/GPL-3.0/bbx attribution card, Reset keyboard, Reset overlay, and Diagnostics modal.

const LINKS_CATALOG = [
  {
    id: "cxl",
    title_zh: "CXL Coop Analyzer 项目主页",
    title_en: "CXL Coop Analyzer Homepage",
    subtitle: "cxlcoop.com",
    url: "https://cxlcoop.com",
    icon: null,
    badge: "CXL",
  },
  {
    id: "maguro",
    title_zh: "Maguro.one（上游作者博客）",
    title_en: "Maguro.one",
    subtitle: "www.maguro.one",
    url: "https://www.maguro.one",
    icon: "assets/links/maguro.jpg",
  },
  {
    id: "reddit",
    title_zh: "合作任务 Reddit 社区",
    title_en: "Co-op subreddit",
    subtitle: "reddit.com/r/starcraft2coop",
    url: "https://www.reddit.com/r/starcraft2coop/",
    icon: "assets/links/reddit.png",
  },
  {
    id: "forums",
    title_zh: "暴雪合作任务官方论坛",
    title_en: "Co-op forums",
    subtitle: "us.forums.blizzard.com",
    url: "https://us.forums.blizzard.com/en/sc2/c/co-op-missions-discussion",
    icon: "assets/links/sc2.png",
  },
  {
    id: "discord",
    title_zh: "合作任务 Discord 社区",
    title_en: "Co-op discord",
    subtitle: "discord.gg/VQnXMdm",
    url: "https://discord.gg/VQnXMdm",
    icon: "assets/links/discord.png",
  },
];

function esc(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export class LinksController {
  constructor(ctx) {
    // ctx: { invoke, i18n, showToast, onHotkeysReset }
    this.ctx = ctx;
    this.lastDiag = null;
  }

  init() {
    this.render();

    const btnResetKb = document.getElementById("links-btn-reset-kb");
    if (btnResetKb) {
      btnResetKb.addEventListener("click", async () => {
        try {
          const statuses = await this.ctx.invoke("apply_hotkeys");
          if (this.ctx.onHotkeysReset) this.ctx.onHotkeysReset(statuses);
          const okCount = (statuses || []).filter((s) => s.registered).length;
          this.ctx.showToast(
            this.ctx.i18n.lang === "zh"
              ? `全局热键已重新注册（生效 ${okCount} 项）`
              : `Global hotkeys re-registered (${okCount} active)`
          );
        } catch (e) {
          this.ctx.showToast(String(e));
        }
      });
    }

    const btnResetOv = document.getElementById("links-btn-reset-overlay");
    if (btnResetOv) {
      btnResetOv.addEventListener("click", async () => {
        try {
          await this.ctx.invoke("reset_overlay_window");
          this.ctx.showToast(
            this.ctx.i18n.lang === "zh"
              ? "叠加层窗口已重置，下次显示将重新创建"
              : "Overlay window reset cleanly"
          );
        } catch (e) {
          this.ctx.showToast(String(e));
        }
      });
    }

    const btnDebug = document.getElementById("links-btn-debug");
    if (btnDebug) {
      btnDebug.addEventListener("click", () => this.openDiagnostics());
    }

    document.getElementById("links-btn-logs")?.addEventListener("click", () => {
      this.ctx.invoke("open_log_folder").catch((e) => this.ctx.showToast(String(e)));
    });

    const diagClose = document.getElementById("diag-close");
    if (diagClose) {
      diagClose.addEventListener("click", () => this.closeDiagnostics());
    }
    const diagRefresh = document.getElementById("diag-refresh");
    if (diagRefresh) {
      diagRefresh.addEventListener("click", () => this.refreshDiagnostics());
    }
    const diagCopy = document.getElementById("diag-copy");
    if (diagCopy) {
      diagCopy.addEventListener("click", () => {
        const pre = document.getElementById("diag-content");
        if (pre && navigator.clipboard) {
          navigator.clipboard.writeText(pre.textContent || "").catch(() => {});
          this.ctx.showToast(this.ctx.i18n.lang === "zh" ? "已复制诊断信息" : "Diagnostics copied");
        }
      });
    }

    window.cxlOpenDiagnostics = () => this.openDiagnostics();
    window.cxlCloseDiagnostics = () => this.closeDiagnostics();
  }

  onLanguageChanged() {
    this.render();
    const modal = document.getElementById("diag-modal");
    if (modal && modal.classList.contains("open")) {
      this.refreshDiagnostics();
    }
  }

  render() {
    const { i18n } = this.ctx;
    const zh = i18n.lang === "zh";

    const grid = document.getElementById("links-grid");
    if (grid) {
      grid.innerHTML = LINKS_CATALOG.map((item) => {
        const title = zh ? item.title_zh : item.title_en;
        const iconHtml = item.icon
          ? `<img class="link-card-ico" src="${item.icon}" alt="" />`
          : `<div class="link-card-badge">${esc(item.badge || "CXL")}</div>`;
        return `
          <a href="#" class="link-card" data-url="${esc(item.url)}">
            ${iconHtml}
            <div class="link-card-body">
              <div class="link-card-title">${esc(title)}</div>
              <div class="link-card-sub num">${esc(item.subtitle)}</div>
            </div>
            <span class="link-card-arrow">↗</span>
          </a>`;
      }).join("");
    }

    const about = document.getElementById("links-about-body");
    if (about) {
      const upstreamDesc = zh
        ? "基于 Maguro 的 StarCraft II Coop Overlay (SCO) v2.48 开发，采用 GPL-3.0 开源协议。"
        : "Based on Maguro's StarCraft II Coop Overlay (SCO) v2.48, GPL-3.0.";
      const bbxDesc = zh
        ? "残酷+ 随机种子复算算法由 bbx 提供，本版逐字节保留 seed_factors.py。"
        : "Seed reconstruction algorithm provided by bbx (seed_factors.py preserved byte-for-byte).";
      const upstreamLink = zh ? "上游 GitHub 仓库" : "Upstream project on GitHub";
      const sourceDesc = zh ? "本程序源码（GPL-3.0）：" : "Source code of this program (GPL-3.0):";
      const verBadge = "· 2026.12.26.2";
      about.innerHTML = `
        <div class="about-title"><strong>CXL Coop Analyzer</strong> <span class="muted num">${esc(verBadge)}</span></div>
        <p>${esc(upstreamDesc)} <a href="#" data-url="https://github.com/FluffyMaguro/SC2_Coop_Overlay" class="inline-link">${esc(upstreamLink)}</a></p>
        <p>${esc(bbxDesc)}</p>
        <p>${esc(sourceDesc)} <a href="#" data-url="https://github.com/cxl99999/CXLCoopAnalyzer/tree/v2026.12.26.2" class="inline-link">github.com/cxl99999/CXLCoopAnalyzer</a></p>
        <p class="muted">${zh ? "数据目录：%LOCALAPPDATA%\\CXLCoopAnalyzer\\（首次接管旧版数据时自动完整备份并校验）。" : "Data directory: %LOCALAPPDATA%\\CXLCoopAnalyzer\\ (first-launch verified backup of legacy data)."}</p>
      `;
    }
  }

  async openDiagnostics() {
    const modal = document.getElementById("diag-modal");
    if (modal) modal.classList.add("open");
    await this.refreshDiagnostics();
  }

  closeDiagnostics() {
    const modal = document.getElementById("diag-modal");
    if (modal) modal.classList.remove("open");
  }

  async refreshDiagnostics() {
    const pre = document.getElementById("diag-content");
    const zh = this.ctx.i18n.lang === "zh";
    if (pre) pre.textContent = zh ? "正在加载…" : "Loading…";
    try {
      const d = await this.ctx.invoke("get_diagnostics");
      this.lastDiag = d;
      const lines = zh
        ? [
            `主进程 PID：${d.pid}   |   后台引擎 PID：${d.sidecar_pid ?? "未启动"}`,
            `数据目录：${d.data_dir}`,
            `日志目录：${d.log_dir}`,
            `截图目录：${d.screenshot_folder}`,
            `叠加层：显示=${d.overlay_visible ? "是" : "否"}，穿透=${d.overlay_click_through ? "是" : "否"}，不透明度=${d.overlay_opacity}`,
            ``,
            `--- 显示器（${(d.monitors || []).length}） ---`,
            ...(d.monitors || []).map((m) => `  #${m.index} ${m.width}×${m.height} @(${m.x},${m.y}) 缩放=${m.scale_percent}% 主屏=${m.primary ? "是" : "否"}`),
            ``,
            `--- 全局热键 ---`,
            ...(d.hotkey_statuses || []).map((h) => `  ${h.action}：${h.display ?? "未设置"} | 已注册=${h.registered ? "是" : "否"} | 错误=${h.error ?? "-"}`),
            ``,
            `--- 录像监控状态 ---`,
            JSON.stringify(d.monitor_status || {}, null, 2),
            ``,
            `--- Logs.txt（末尾） ---`,
            (d.logs && d.logs["Logs.txt"]) || "（空）",
            ``,
            `--- sidecar_stderr.log（末尾） ---`,
            (d.logs && d.logs["sidecar_stderr.log"]) || "（空）",
            ``,
            `--- 崩溃日志 ---`,
            `sidecar_crash.log：${(d.logs && d.logs["sidecar_crash.log"]) || "（无）"}`,
            `crash_trace.txt：${(d.logs && d.logs["crash_trace.txt"]) || "（无）"}`,
          ]
        : [
            `App PID: ${d.pid}   |   Sidecar PID: ${d.sidecar_pid ?? "not started"}`,
            `Data Dir: ${d.data_dir}`,
            `Log Dir: ${d.log_dir}`,
            `Screenshot Dir: ${d.screenshot_folder}`,
            `Overlay: visible=${d.overlay_visible}, click_through=${d.overlay_click_through}, opacity=${d.overlay_opacity}`,
            ``,
            `--- Monitors (${(d.monitors || []).length}) ---`,
            ...(d.monitors || []).map((m) => `  #${m.index} ${m.width}x${m.height} @(${m.x},${m.y}) scale=${m.scale_percent}% primary=${m.primary}`),
            ``,
            `--- Global Hotkeys ---`,
            ...(d.hotkey_statuses || []).map((h) => `  ${h.action}: display=${h.display ?? "None"} spec=${h.tauri_spec ?? "-"} registered=${h.registered} err=${h.error ?? "-"}`),
            ``,
            `--- Replay Monitor ---`,
            JSON.stringify(d.monitor_status || {}, null, 2),
            ``,
            `--- Logs.txt (tail) ---`,
            (d.logs && d.logs["Logs.txt"]) || "(empty)",
            ``,
            `--- sidecar_stderr.log (tail) ---`,
            (d.logs && d.logs["sidecar_stderr.log"]) || "(empty)",
            ``,
            `--- Crash Logs ---`,
            `sidecar_crash.log: ${(d.logs && d.logs["sidecar_crash.log"]) || "(none)"}`,
            `crash_trace.txt: ${(d.logs && d.logs["crash_trace.txt"]) || "(none)"}`,
          ];
      if (pre) pre.textContent = lines.join("\n");
    } catch (e) {
      if (pre) pre.textContent = zh ? `诊断信息加载失败：${e}` : `Diagnostics error: ${e}`;
    }
  }
}
