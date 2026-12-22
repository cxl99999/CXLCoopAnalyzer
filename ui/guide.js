// Quick start: shown once after the language and upload questions, and on request from Settings.
// It names the hotkey that is actually set, the ways to hide the overlay, and where to change both.
const byId = (id) => document.getElementById(id);

export class GuideController {
  constructor(ctx) {
    this.ctx = ctx; // { invoke, i18n, state, saveSettingsPatch, openHotkeySettings }
    this.dialog = byId("quick-start");
    this.dialog.addEventListener("close", () => this.closed());
    byId("guide-close").addEventListener("click", () => this.dialog.close());
    byId("guide-hotkeys").addEventListener("click", () => {
      this.dialog.close();
      this.ctx.openHotkeySettings();
    });
    byId("guide-open").addEventListener("click", () => this.open());
  }

  start() {
    this.askWhenVisible();
  }

  async askWhenVisible() {
    if (this.ctx.state.settings.quick_start_shown || this.dialog.open) return;
    try {
      // null: this run never shows it (test mode). false: the window is hidden or still starting.
      const visible = await this.ctx.invoke("telemetry", { action: "guide" });
      if (visible === null) return;
      const settings = this.ctx.state.settings;
      if (settings.quick_start_shown) return;
      // After the upload question, and never on top of another dialog.
      if (visible && settings.telemetry_asked && !document.querySelector("dialog[open]")) {
        this.open();
        return;
      }
    } catch { /* Never block startup on an unavailable host. */ }
    setTimeout(() => this.askWhenVisible(), 1000);
  }

  open() {
    if (this.dialog.open) return;
    this.render();
    this.dialog.showModal();
  }

  closed() {
    if (!this.ctx.state.settings.quick_start_shown) {
      this.ctx.saveSettingsPatch({ quick_start_shown: true });
    }
  }

  render() {
    const tr = (key) => this.ctx.i18n.tr(key);
    const settings = this.ctx.state.settings;
    const seconds = Number(settings.duration ?? 60);
    byId("guide-auto").textContent = seconds > 0
      ? tr("The overlay shows the result on its own and hides again after {n} seconds.").replace("{n}", seconds)
      : tr("The overlay shows the result on its own and stays until you hide it.");

    const hotkey = settings["hotkey_show/hide"];
    const line = byId("guide-hotkey");
    line.textContent = "";
    if (hotkey) {
      const [before, after] = tr("Press {key} at any time, also while you are in a game.").split("{key}");
      const key = document.createElement("kbd");
      key.textContent = hotkey;
      line.append(before, key, after || "");
    } else {
      line.textContent = tr("No hotkey is set for this yet.");
    }
  }
}
