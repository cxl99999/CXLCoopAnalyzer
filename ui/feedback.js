// Feedback page. The form is sent only when the user presses Send; device details are attached
// only while the box is ticked, and the host (not this page) supplies them.
const LIMIT = 2000;
const ERRORS = {
  rejected: "The server did not accept this message. Please try again later.",
  full: "Too many messages are still waiting to be sent. Please write again once they have gone out.",
  busy: "Sending…",
};

export class FeedbackController {
  constructor(ctx) {
    this.ctx = ctx;
    const byId = (id) => document.getElementById(id);
    this.form = byId("feedback-form");
    this.category = byId("feedback-category");
    this.message = byId("feedback-message");
    this.contact = byId("feedback-contact");
    this.device = byId("feedback-device");
    this.details = byId("feedback-device-details");
    this.preview = byId("feedback-device-preview");
    this.count = byId("feedback-count");
    this.button = byId("feedback-send");
    this.status = byId("feedback-status");
    this.pendingLine = byId("feedback-pending");
    this.state = null; // null | "sending" | "ok" | "queued" | an error code
    this.pending = 0;  // messages kept on this PC until the service takes them
    this.previewLoaded = false;

    this.form.addEventListener("input", () => this.changed());
    this.form.addEventListener("change", () => this.changed());
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.send();
    });
    this.details.addEventListener("toggle", () => this.loadPreview());
    this.ready = ctx.listen("feedback:result", ({ payload }) => this.finish(payload))
      .then(() => true, () => false);
    ctx.listen("feedback:outbox", ({ payload }) => this.setPending(payload?.pending)).catch(() => {});
    this.render();
  }

  // Loads the outbox count and lets the sidecar resume sending what an earlier run left behind.
  async start() {
    try {
      this.setPending((await this.ctx.invoke("feedback", { action: "status" }))?.pending);
    } catch {
      // The count is informational; sending still works without it.
    }
  }

  setPending(count) {
    if (Number.isInteger(count) && count >= 0) this.pending = count;
    this.render();
  }

  kind() {
    return this.form.querySelector('input[name="feedback-kind"]:checked')?.value || "";
  }

  complete() {
    return Boolean(this.kind() && this.category.value && this.message.value.trim());
  }

  changed() {
    // Editing after a result clears it, so an old "Sent" never sits next to new text.
    if (this.state && this.state !== "sending") this.state = null;
    this.render();
  }

  async loadPreview() {
    if (!this.details.open || this.previewLoaded) return;
    const { i18n, invoke } = this.ctx;
    this.preview.textContent = i18n.tr("Loading preview…");
    try {
      const result = await invoke("feedback", { action: "preview" });
      this.preview.textContent = result.text;
      this.previewLoaded = true;
    } catch {
      this.preview.textContent = i18n.tr("Preview unavailable. Please try again.");
    }
  }

  async send() {
    if (this.state === "sending" || !this.complete()) return;
    this.state = "sending";
    this.render();
    // A reply that never arrives must not leave the form locked.
    this.deadline = setTimeout(() => this.finish({ ok: false, error: "network" }), 30000);
    const form = {
      kind: this.kind(),
      category: this.category.value,
      message: this.message.value,
      contact: this.contact.value,
      include_device: this.device.checked,
    };
    try {
      if (!(await this.ready)) throw new Error("no listener");
      const started = await this.ctx.invoke("feedback", { action: "send", form });
      if (!started?.ok) this.finish(started || { ok: false, error: "network" });
    } catch {
      this.finish({ ok: false, error: "network" });
    }
  }

  finish(result) {
    if (this.state !== "sending") return;
    clearTimeout(this.deadline);
    if (Number.isInteger(result?.pending)) this.pending = result.pending;
    if (result?.ok) {
      // Keep the contact and the device choice for a follow-up message.
      this.message.value = "";
      this.category.value = "";
      this.form.querySelectorAll('input[name="feedback-kind"]').forEach((radio) => { radio.checked = false; });
      // Queued: the service could not take it now, the app keeps it and sends it later.
      this.state = result.queued ? "queued" : "ok";
    } else {
      this.state = result?.error || "network";
    }
    this.render();
  }

  render() {
    const { i18n } = this.ctx;
    const sending = this.state === "sending";
    this.message.placeholder = i18n.tr("Feedback message placeholder");
    this.contact.placeholder = i18n.tr("Feedback contact placeholder");
    this.count.textContent = `${this.message.value.length} / ${LIMIT}`;
    this.details.hidden = !this.device.checked;
    this.button.disabled = sending || !this.complete();
    this.button.textContent = i18n.tr(sending ? "Sending…" : "Send feedback");
    for (const field of this.form.querySelectorAll("input, select, textarea")) field.disabled = sending;
    const done = this.state === "ok" || this.state === "queued";
    const text = !this.state || sending ? ""
      : this.state === "ok" ? "Sent. Thank you!"
      : this.state === "queued" ? "Saved. It will be sent to the author automatically. Thank you!"
      : ERRORS[this.state] || "Could not send. Check your connection and try again. Your text is still here.";
    this.status.textContent = text ? i18n.tr(text) : "";
    this.status.dataset.state = done ? "ok" : text ? "error" : "";
    this.pendingLine.hidden = this.pending === 0;
    this.pendingLine.textContent = this.pending === 0 ? ""
      : i18n.tr("Messages waiting to be sent: {n}. The app sends them automatically.").replace("{n}", this.pending);
  }
}
