const RELEASES = "https://github.com/cxl99999/CXLCoopAnalyzer/releases/latest";

export class UpdateController {
  constructor(ctx, enabled) {
    this.ctx = ctx;
    this.toggle = document.getElementById("set-update-check");
    this.button = document.getElementById("update-check-now");
    this.status = document.getElementById("update-status");
    this.toggle.checked = enabled;
    this.toggle.disabled = this.button.disabled = false;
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
    this.ready = ctx.listen("updates:result", ({ payload }) => this.result(payload))
      .then(() => true, () => false);
  }

  start() {
    if (this.toggle.checked) this.check(false);
  }

  async check(manual) {
    if (manual) {
      if (this.button.disabled) return;
      this.button.disabled = true;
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
      this.button.disabled = false;
    }
    if (result.ok) this.available = result.newer ? result.latest : null;
    this.render();
  }

  render() {
    const { i18n, version } = this.ctx;
    const result = this.manualResult;
    this.status.textContent = !result ? ""
      : !result.ok ? i18n.tr("Could not check. Try again later.")
      : result.newer ? i18n.tr("Version {version} is available").replace("{version}", result.latest)
      : i18n.tr("You have the latest version ({version})").replace("{version}", version);

    let link = document.getElementById("footer-update");
    if (!this.toggle.checked || !this.available) {
      link?.remove();
      return;
    }
    if (!link) {
      link = document.createElement("a");
      link.id = "footer-update";
      link.href = "#";
      link.dataset.url = RELEASES;
      document.getElementById("footer-version").after(link);
    }
    link.textContent = i18n.tr("Version {version} available").replace("{version}", this.available);
  }
}
