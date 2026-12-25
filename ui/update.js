const RELEASES = "https://github.com/cxl99999/CXLCoopAnalyzer/releases/latest";

const DISMISSED = "cxl.update.dismissed";

export class UpdateController {
  constructor(ctx, enabled) {
    this.ctx = ctx;
    this.toggle = document.getElementById("set-update-check");
    this.button = document.getElementById("update-check-now");
    this.status = document.getElementById("update-status");
    this.toggle.checked = enabled;
    this.footerButton = document.getElementById("footer-check");
    this.popup = document.getElementById("update-popup");
    this.toggle.disabled = this.button.disabled = this.footerButton.disabled = false;
    this.toggle.addEventListener("change", async () => {
      const checked = this.toggle.checked;
      this.toggle.disabled = true;
      this.render();
      const saved = await ctx.saveSettingsPatch({ update_check: checked });
      this.toggle.checked = saved ? saved.update_check !== false : !checked;
      this.toggle.disabled = false;
      this.render();
      if (checked && this.toggle.checked) this.start();
    });
    this.button.addEventListener("click", () => this.check(true));
    this.footerButton.addEventListener("click", () => this.check(true));
    for (const id of ["update-popup-later", "update-popup-open"]) {
      document.getElementById(id).addEventListener("click", () => this.dismiss());
    }
    this.ready = ctx.listen("updates:result", ({ payload }) => this.result(payload))
      .then(() => true, () => false);
  }

  start() {
    if (this.toggle.checked) this.check(false);
  }

  async check(manual) {
    if (manual) {
      if (this.button.disabled) return;
      this.button.disabled = this.footerButton.disabled = true;
      this.manualResult = null;
      this.render();
      // A sidecar exit between accepting the command and emitting the result
      // must not leave the button disabled for the rest of this session.
      this.deadline = setTimeout(() => this.result({ manual, ok: false }), 30000);
    }
    try {
      if (await this.ready) {
        await this.ctx.invoke("sidecar_update_check", { manual });
        return;
      }
    } catch {
      // The status next to the manual button is the only failure UI.
    }
    this.result({ manual, ok: false });
  }

  result(result) {
    if (result.manual) {
      clearTimeout(this.deadline);
      this.manualResult = result;
      this.button.disabled = this.footerButton.disabled = false;
    }
    if (result.ok) this.available = result.newer ? result.latest : null;
    // At startup each version pops up until it has been closed once. Asking by hand always shows it.
    if (!this.shown()) this.popup.hidden = true;
    else if (result.ok && (result.manual || this.dismissed() !== this.available)) this.popup.hidden = false;
    this.render();
  }

  // Turning the startup check off hides its notice, but not the answer to a check made by hand.
  shown() {
    return !!this.available && (this.toggle.checked || !!this.manualResult?.newer);
  }

  dismissed() {
    try { return localStorage.getItem(DISMISSED); } catch { return null; }
  }

  dismiss() {
    this.popup.hidden = true;
    try { localStorage.setItem(DISMISSED, this.available || ""); } catch { /* shown again next time */ }
  }

  render() {
    const { i18n, version } = this.ctx;
    const result = this.manualResult;
    this.status.textContent = !result ? ""
      : !result.ok ? i18n.tr("Could not check. Try again later.")
      : result.newer ? i18n.tr("Version {version} is available").replace("{version}", result.latest)
      : i18n.tr("You have the latest version ({version})").replace("{version}", version);

    this.footerButton.textContent = i18n.tr(this.footerButton.disabled ? "Checking…"
      : !result ? "Check for updates" : !result.ok ? "Check failed, retry" : "Up to date");

    let link = document.getElementById("footer-update");
    this.footerButton.hidden = this.shown();
    if (!this.shown()) {
      this.popup.hidden = true;
      link?.remove();
      return;
    }
    document.getElementById("update-popup-title").textContent =
      i18n.tr("New version {version}").replace("{version}", this.available);
    if (!link) {
      link = document.createElement("a");
      link.id = "footer-update";
      link.href = "#";
      link.dataset.url = RELEASES;
      document.getElementById("footer-version").after(link);
    }
    link.textContent = i18n.tr("New version {version}").replace("{version}", this.available);
  }
}
