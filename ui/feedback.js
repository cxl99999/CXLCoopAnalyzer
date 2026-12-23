// Feedback page. The form is sent only when the user presses Send; device details are attached
// only while the box is ticked, and the host (not this page) supplies them. Screenshots are only
// the pictures the user adds here, by choosing files or pasting.
const LIMIT = 2000;
const MAX_SHOTS = 3;
const SHOT_BYTES = 300 * 1024;
const SHOT_SIDE = 1920;
const SHOT_TYPES = /^image\/(png|jpeg|webp|bmp)$/;

const toBlob = (canvas, type, quality) => new Promise((resolve) => canvas.toBlob(resolve, type, quality));

// Shrinks a picture inside this window: longest side 1920 px, WebP (JPEG where WebP cannot be
// written), at most 300 KB. Drawing it again also leaves behind any metadata the file carried.
export async function prepareImage(file) {
  const bitmap = await createImageBitmap(file);
  try {
    let scale = Math.min(1, SHOT_SIDE / Math.max(bitmap.width, bitmap.height));
    for (let round = 0; round < 8; round++) {
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(bitmap.width * scale));
      canvas.height = Math.max(1, Math.round(bitmap.height * scale));
      canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      for (const quality of [0.82, 0.68, 0.52]) {
        let blob = await toBlob(canvas, "image/webp", quality);
        if (!blob || blob.type !== "image/webp") blob = await toBlob(canvas, "image/jpeg", quality);
        if (blob && blob.size <= SHOT_BYTES) {
          const data = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
            reader.onerror = () => reject(reader.error);
            reader.readAsDataURL(blob);
          });
          return { data, bytes: blob.size, url: URL.createObjectURL(blob) };
        }
      }
      scale *= 0.8;
    }
    throw new Error("picture stays too large");
  } finally {
    bitmap.close?.();
  }
}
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
    this.shotsBox = byId("feedback-shots");
    this.addShot = byId("feedback-add-shot");
    this.file = byId("feedback-file");
    this.shotsStatus = byId("feedback-shots-status");
    this.shots = [];     // { data: base64, bytes, url: thumbnail }
    this.reading = 0;    // pictures being shrunk right now
    this.shotError = "";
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
    this.addShot.addEventListener("click", () => this.file.click());
    this.file.addEventListener("change", () => {
      const files = [...(this.file.files || [])];
      this.file.value = "";
      this.addImages(files);
    });
    document.addEventListener("paste", (event) => this.pasted(event));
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
    return Boolean(this.kind() && this.category.value && this.message.value.trim()) && this.reading === 0;
  }

  // Ctrl+V anywhere on this page. Text pasted into a field is left alone.
  pasted(event) {
    if (this.form.offsetParent === null || this.state === "sending") return;
    const files = [...(event.clipboardData?.files || [])].filter((file) => String(file.type).startsWith("image/"));
    if (!files.length) return;
    event.preventDefault();
    this.addImages(files);
  }

  async addImages(files) {
    if (this.state === "sending") return;
    this.shotError = "";
    for (const file of files) {
      if (!SHOT_TYPES.test(file.type)) {
        this.shotError = "Only PNG, JPG, WebP or BMP pictures can be added.";
        continue;
      }
      if (this.shots.length + this.reading >= MAX_SHOTS) {
        this.shotError = "At most 3 screenshots.";
        break;
      }
      this.reading++;
      this.render();
      try {
        this.shots.push(await (this.ctx.prepareImage || prepareImage)(file));
      } catch {
        this.shotError = "Could not read that picture.";
      } finally {
        this.reading--;
      }
    }
    this.changed();
  }

  removeShot(index) {
    if (this.state === "sending") return;
    const [shot] = this.shots.splice(index, 1);
    if (shot?.url) URL.revokeObjectURL(shot.url);
    this.shotError = "";
    this.changed();
  }

  clearShots() {
    for (const shot of this.shots) if (shot.url) URL.revokeObjectURL(shot.url);
    this.shots = [];
    this.shotError = "";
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
    // Screenshots take longer to upload; the app itself gives up on them after a minute.
    this.deadline = setTimeout(() => this.finish({ ok: false, error: "network" }), this.shots.length ? 120000 : 30000);
    const form = {
      kind: this.kind(),
      category: this.category.value,
      message: this.message.value,
      contact: this.contact.value,
      include_device: this.device.checked,
      images: this.shots.map((shot) => shot.data),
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
      this.clearShots();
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
    this.renderShots(sending);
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

  renderShots(sending) {
    const { i18n } = this.ctx;
    this.shotsBox.hidden = this.shots.length === 0;
    this.shotsBox.replaceChildren(...this.shots.map((shot, index) => {
      const item = document.createElement("div");
      item.className = "feedback-shot";
      const picture = document.createElement("img");
      picture.src = shot.url;
      picture.alt = `${i18n.tr("Attached screenshot")} ${index + 1}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "feedback-shot-remove";
      remove.textContent = "×";
      remove.title = i18n.tr("Remove screenshot");
      remove.setAttribute("aria-label", `${i18n.tr("Remove screenshot")} ${index + 1}`);
      remove.disabled = sending;
      remove.addEventListener("click", () => this.removeShot(index));
      item.append(picture, remove);
      return item;
    }));
    this.addShot.disabled = sending || this.shots.length + this.reading >= MAX_SHOTS;
    const kb = Math.round(this.shots.reduce((sum, shot) => sum + shot.bytes, 0) / 1024);
    this.shotsStatus.textContent = this.reading ? i18n.tr("Reading picture…")
      : this.shotError ? i18n.tr(this.shotError)
      : this.shots.length ? `${this.shots.length} / ${MAX_SHOTS} · ${kb} KB` : "";
    this.shotsStatus.dataset.state = !this.reading && this.shotError ? "error" : "";
  }
}
