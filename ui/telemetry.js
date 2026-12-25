// Only the sidecar can send data. Preview and status are local, read-only queries.
const byId = id => document.getElementById(id);
const details = "https://github.com/cxl99999/CXLCoopAnalyzer#data-upload";

export class TelemetryController {
  constructor(ctx) {
    this.ctx = ctx;
    this.status = null;
    this.busy = false;
    this.generation = 0;
    this.previewId = 0;
    this.ready = false;
    this.prompt = byId("telemetry-prompt");
    this.preview = byId("telemetry-preview");
    this.confirmation = byId("telemetry-forget");
    this.device = byId("set-telemetry-device");
    this.matches = byId("set-telemetry-matches");
    this.forget = byId("telemetry-forget-open");
    this.feedback = byId("telemetry-status");
    const click = (id, fn) => byId(id).addEventListener("click", fn);
    click("prompt-preview", () => this.openPreview());
    click("telemetry-preview-open", () => this.openPreview());
    click("telemetry-preview-close", () => this.preview.close());
    this.preview.addEventListener("close", () => {
      if (this.preview.open) return;
      this.previewId++;
      byId("preview-device").textContent = byId("preview-matches").textContent = "";
      byId("preview-count").textContent = "";
    });
    click("prompt-details", () => ctx.invoke("open_external_url", { url: details }).catch(() => {}));
    click("prompt-confirm", () => this.save(byId("prompt-device").checked, byId("prompt-matches").checked,
      byId("prompt-errors").checked ? { error_reports: true } : {}));
    click("prompt-decline", () => this.save(false, false));
    this.prompt.addEventListener("cancel", event => {
      event.preventDefault();
      this.save(false, false);
    });
    for (const input of [this.device, this.matches]) {
      input.addEventListener("change", () => this.save(this.device.checked, this.matches.checked));
    }
    click("telemetry-forget-open", () => this.confirmation.showModal());
    click("forget-cancel", () => this.confirmation.close());
    click("forget-confirm", () => this.deleteData());
    this.listener = ctx.listen("telemetry:declined", () => {
      this.generation++;
      if (this.preview.open) this.preview.close();
      this.prompt.close();
      this.applyChoices({ telemetry_asked: true, telemetry_device: false, telemetry_matches: false });
      this.refresh();
    });
  }

  call(action) {
    return this.ctx.invoke("telemetry", { action });
  }

  start() {
    if (this.ready) return;
    this.ready = true;
    this.refresh();
    this.listener.then(() => this.askWhenVisible()).catch(() => {});
  }

  async askWhenVisible() {
    if (this.ctx.state.settings.telemetry_asked || this.prompt.open) return;
    try {
      // The host checks actual window visibility, startup minimization and test mode.
      const visible = await this.call("prompt");
      if (visible === null) return;
      if (visible && !this.busy && !this.preview.open && !this.confirmation.open && await this.call("shown")) {
        if (this.ctx.state.settings.telemetry_asked || this.busy) {
          await this.call("closed");
          return;
        }
        byId("prompt-device").checked = byId("prompt-matches").checked = byId("prompt-errors").checked = false;
        this.prompt.showModal();
        return;
      }
    } catch { /* Never block startup on an unavailable host. */ }
    setTimeout(() => this.askWhenVisible(), 1000);
  }

  applyChoices({ telemetry_asked, telemetry_device, telemetry_matches }) {
    Object.assign(this.ctx.state.settings, { telemetry_asked, telemetry_device, telemetry_matches });
    this.device.checked = telemetry_device === true;
    this.matches.checked = telemetry_matches === true;
  }

  setBusy(value) {
    this.busy = value;
    const blocked = value || !this.status || this.status.forget_pending;
    this.device.disabled = this.matches.disabled = !!(blocked || this.status?.invalid);
    this.forget.disabled = !!blocked;
    for (const control of this.prompt.querySelectorAll("input,button")) control.disabled = value;
  }

  async save(device, matches, extra = {}) {
    if (this.busy || (!this.prompt.open && this.device.disabled)) return;
    const id = ++this.generation;
    this.setBusy(true);
    byId("prompt-error").hidden = true;
    const saved = await this.ctx.saveSettingsPatch({
      telemetry_asked: true, telemetry_device: device, telemetry_matches: matches, ...extra,
    });
    this.setBusy(false);
    if (id !== this.generation) return;
    if (!saved) {
      this.applyChoices(this.ctx.state.settings);
      const error = this.prompt.open ? byId("prompt-error") : this.feedback;
      error.hidden = false;
      error.textContent = this.ctx.i18n.tr("Could not save your choice. Please try again.");
      return;
    }
    this.applyChoices(saved);
    if (extra.error_reports) {
      this.ctx.state.settings.error_reports = saved.error_reports === true;
      byId("set-error-reports").checked = saved.error_reports === true;
    }
    if (this.prompt.open) {
      this.prompt.close();
      this.call("closed").catch(() => {});
    }
    this.refresh();
  }

  async openPreview() {
    const id = ++this.previewId;
    const { i18n } = this.ctx;
    const count = byId("preview-count");
    byId("preview-device").textContent = i18n.tr("Loading preview…");
    byId("preview-matches").textContent = count.textContent = "";
    this.preview.showModal();
    try {
      const result = await this.call("preview");
      if (id !== this.previewId || !this.preview.open) return;
      // Preserve the sidecar's exact masked JSON bytes. Names are untrusted text.
      byId("preview-device").textContent = result.device;
      byId("preview-matches").textContent = result.matches;
      count.textContent = i18n.lang === "zh"
        ? `待上传 ${result.pending} 局${result.matches ? "，下方展示其中一局" : ""}`
        : `Pending matches: ${result.pending}${result.matches ? " · One example below" : ""}`;
    } catch {
      if (id === this.previewId && this.preview.open) {
        byId("preview-device").textContent = i18n.tr("Preview unavailable. Please try again.");
      }
    }
  }

  async deleteData() {
    if (this.busy || !this.confirmation.open) return;
    this.confirmation.close();
    this.generation++;
    this.setBusy(true);
    this.feedback.textContent = this.ctx.i18n.tr("Stopping uploads and requesting deletion…");
    try {
      const status = await this.call("forget");
      this.setBusy(false);
      this.applyStatus(status);
      if (!status.deleted && !status.forget_pending && !status.invalid) {
        this.feedback.textContent = this.ctx.i18n.tr("Uploads stopped. No data to delete.");
      }
    } catch {
      this.feedback.textContent = this.ctx.i18n.tr("Could not confirm deletion. Check the upload status and try again.");
    } finally {
      this.setBusy(false);
      this.scheduleRefresh();
    }
  }

  applyStatus(status) {
    this.status = status;
    this.applyChoices(status);
    this.setBusy(this.busy);
    this.renderStatus();
  }

  renderStatus() {
    const s = this.status;
    if (!s || this.busy) return;
    const { i18n } = this.ctx;
    const zh = i18n.lang === "zh";
    const sent = s.last_sent ? new Date(s.last_sent).toLocaleString(zh ? "zh-CN" : "en") : (zh ? "无" : "Never");
    const parts = [zh ? `上次成功发送 ${sent} · 待上传 ${s.pending} 局` : `Last upload: ${sent} · Pending matches: ${s.pending}`];
    if (s.invalid) parts.push(i18n.tr("Invalid upload credentials"));
    else if (s.forget_pending) parts.push(i18n.tr("Uploads stopped. The deletion request will retry automatically."));
    else if (s.deleted) {
      const { devices, match_sources, matches, accounts } = s.deleted;
      parts.push(zh
        ? `已删除设备记录 ${devices} 条、对局来源 ${match_sources} 条、对局 ${matches} 局、账号 ${accounts} 个。`
        : `Deleted: ${devices} device records, ${match_sources} match sources, ${matches} matches, ${accounts} accounts.`);
    }
    this.feedback.classList.toggle("error", !!s.invalid);
    this.feedback.textContent = parts.join(" · ");
  }

  scheduleRefresh() {
    clearTimeout(this.timer);
    if (this.ready && this.ctx.state.activePage === "settings") {
      this.timer = setTimeout(() => this.refresh(), this.status?.forget_pending ? 1000 : 5000);
    }
  }

  // Poll only on the settings page. Ignore replies overtaken by a user decision.
  async refresh() {
    clearTimeout(this.timer);
    if (!this.ready || this.ctx.state.activePage !== "settings") return;
    if (!this.busy) {
      const id = ++this.generation;
      try {
        const status = await this.call("status");
        if (id === this.generation) this.applyStatus(status);
      } catch {
        if (id === this.generation) this.feedback.textContent = this.ctx.i18n.tr("Upload status unavailable");
      }
      if (id !== this.generation) return;
    }
    this.scheduleRefresh();
  }
}
