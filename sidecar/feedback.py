"""Send the messages the user writes on the Feedback page. Nothing leaves without the Send button.

Feedback does not depend on the upload consent and carries no upload identity. The only
identifier is a random number kept for this purpose, so the service can limit repeats.

A message the service cannot take right now (no connection, a busy day on the service) is kept
in a small local outbox and sent again later without bothering the user.
"""
import json
import os
import re
import secrets
import threading
import time

import telemetry
import telemetry_payload
from sco_brutal_plus.branding import VERSION

DEFAULTS = {"feedback_client_id": ""}
KINDS = ("bug", "idea", "other")
CATEGORIES = ("overlay", "ally_card", "brutal_plus", "games", "statistics", "weeklies", "players",
              "replays", "hotkeys", "settings", "install", "performance", "upload", "other")
# The service accepts 4000 UTF-16 units. The form stops at 2000, which also covers non-BMP text.
MAX_MESSAGE = 2000
MAX_CONTACT = 200
CLIENT_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)

OUTBOX_FILE = "feedback_outbox.json"
MAX_PENDING = 20
MAX_AGE = 14 * 86400
BACKOFF = (300, 1800, 7200, 21600)
FIRST_RETRY = 20  # after startup, give the app time to settle
BETWEEN = 2       # pause between two queued messages


def context(hardware):
    """What "attach device details" adds: system, WebView2, displays and machine model."""
    clean = telemetry_payload._hardware(hardware if isinstance(hardware, dict) else {})
    return {key: clean[key] for key in ("os", "webview2", "displays", "machine") if key in clean}


def _fields(kind, category, message, contact):
    if kind not in KINDS:
        raise ValueError("kind")
    if category not in CATEGORIES:
        raise ValueError("category")
    message = message.strip() if isinstance(message, str) else ""
    if not 1 <= len(message) <= MAX_MESSAGE:
        raise ValueError("message")
    contact = contact.strip() if isinstance(contact, str) else ""
    if len(contact) > MAX_CONTACT:
        raise ValueError("contact")
    return message, contact


def build(form, client_id, language, hardware):
    """Validate the form and return the request body. Raises ValueError naming the bad field."""
    if not isinstance(form, dict):
        raise ValueError("form")
    message, contact = _fields(form.get("kind"), form.get("category"), form.get("message"), form.get("contact"))
    body = {"schema": 1, "client_id": client_id, "app_version": VERSION,
            "language": "zh" if language == "zh" else "en",
            "kind": form["kind"], "category": form["category"], "message": message}
    if contact:
        body["contact"] = contact
    if form.get("include_device") is True:
        details = context(hardware)
        if details:
            body["context"] = details
    return body


def stored(body):
    """Rebuild a queued body from the outbox file, keeping only what a real form could have produced."""
    if not isinstance(body, dict) or not isinstance(body.get("client_id"), str):
        raise ValueError("body")
    if not CLIENT_ID.fullmatch(body["client_id"]):
        raise ValueError("client_id")
    message, contact = _fields(body.get("kind"), body.get("category"), body.get("message"), body.get("contact"))
    version = body.get("app_version")
    if not isinstance(version, str) or not 1 <= len(version) <= 32:
        raise ValueError("app_version")
    out = {"schema": 1, "client_id": body["client_id"], "app_version": version,
           "language": "zh" if body.get("language") == "zh" else "en",
           "kind": body["kind"], "category": body["category"], "message": message}
    if contact:
        out["contact"] = contact
    details = context(body.get("context"))
    if details:
        out["context"] = details
    return out


class Sender:
    def __init__(self, engine, emit):
        self.engine = engine
        self.emit = emit
        self.busy = threading.Lock()   # one request at a time, new or queued
        self.guard = threading.Lock()  # protects the fields below
        self.items = None              # [{"queued_at": epoch seconds, "body": {...}}], loaded on first use
        self.next_try = 0.0
        self.failures = 0
        self.wake = threading.Event()
        self.stopped = threading.Event()
        self.worker = None

    # ---------------------------------------------------------------- outbox

    def _path(self):
        return os.path.join(str(self.engine.data_dir), OUTBOX_FILE)

    def _load(self):
        """Call with guard held."""
        if self.items is not None:
            return
        self.items = []
        try:
            with open(self._path(), encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError):
            return
        now = time.time()
        entries = raw.get("items") if isinstance(raw, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            try:
                queued_at = float(entry["queued_at"])
                if not 0 <= now - queued_at <= MAX_AGE:
                    continue
                self.items.append({"queued_at": queued_at, "body": stored(entry["body"])})
            except (KeyError, TypeError, ValueError):
                continue
        del self.items[MAX_PENDING:]
        if self.items:
            self.next_try = now + FIRST_RETRY

    def _save(self):
        """Call with guard held. A failed write keeps the messages in memory for this run."""
        path = self._path()
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"version": 1, "items": self.items}, handle, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError as exc:
            self.engine._append_log("[feedback] outbox " + type(exc).__name__)

    def _ensure_worker(self):
        """Call with guard held."""
        if self.items and not self.stopped.is_set() and (self.worker is None or not self.worker.is_alive()):
            self.worker = threading.Thread(target=self._drain, name="feedback-outbox", daemon=True)
            self.worker.start()
        self.wake.set()

    def status(self):
        with self.guard:
            self._load()
            self._ensure_worker()
            return {"pending": len(self.items)}

    def stop(self):
        self.stopped.set()
        self.wake.set()

    # ----------------------------------------------------------------- sending

    def preview(self, hardware):
        return {"text": telemetry.encode(context(hardware))}

    def start(self, form, hardware):
        """Validate now, send on a worker thread. The result arrives as a feedback_result event."""
        if not self.busy.acquire(blocking=False):
            return {"ok": False, "error": "busy"}
        try:
            target = telemetry.endpoint()
            if not target:
                # Isolated and QA runs may only talk to a loopback test service.
                self.busy.release()
                return {"ok": False, "error": "unavailable"}
            with self.guard:
                self._load()
                if len(self.items) >= MAX_PENDING:
                    self.busy.release()
                    return {"ok": False, "error": "full"}
            with self.engine.lock:
                cfg = self.engine.settings
                client_id = cfg.get("feedback_client_id")
                if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id):
                    client_id = secrets.token_hex(16)
                    cfg["feedback_client_id"] = client_id
                    self.engine._write_settings_locked()
                body = build(form, client_id, cfg.get("language"), hardware)
        except ValueError as exc:
            self.busy.release()
            return {"ok": False, "error": "invalid", "field": str(exc)}
        except Exception:
            self.busy.release()
            raise
        threading.Thread(target=self._send_new, args=(target, body), name="feedback", daemon=True).start()
        return {"ok": True, "started": True}

    def _post(self, target, body):
        """Returns "sent", "rejected" or the number of seconds to wait before trying again."""
        raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        try:
            code, reply = telemetry.post(target, "feedback", raw, lambda: True)
        except Exception as exc:
            # Never log the body: it holds the user's own words and contact.
            self.engine._append_log("[feedback] " + type(exc).__name__)
            return self._backoff()
        self.engine._append_log(f"[feedback] HTTP {code}")
        if code == 200 and reply.get("ok") is True:
            return "sent"
        if code in (200, 400, 413):
            return "rejected"  # the same request would be refused again
        delay = reply.get("retry_after_s") if code == 429 else None
        return delay if type(delay) is int and delay > 0 else self._backoff()

    def _backoff(self):
        return BACKOFF[min(self.failures, len(BACKOFF) - 1)]

    def _send_new(self, target, body):
        try:
            outcome = self._post(target, body)
            with self.guard:
                if outcome == "sent":
                    result = {"ok": True, "queued": False}
                elif outcome == "rejected":
                    result = {"ok": False, "error": "rejected"}
                else:
                    self.items.append({"queued_at": time.time(), "body": body})
                    self._save()
                    # A queued message never shortens a wait the service already asked for.
                    self.next_try = max(self.next_try, time.time() + outcome)
                    self.failures += 1
                    result = {"ok": True, "queued": True}
                result["pending"] = len(self.items)
        finally:
            self.busy.release()
        self.emit({"event": "feedback_result", **result})
        with self.guard:
            self._ensure_worker()

    def _paused(self):
        monitor = getattr(self.engine, "monitor", None)
        return bool(monitor and (monitor.is_in_match() or monitor.upload_paused))

    def _drain(self):
        while not self.stopped.is_set():
            with self.guard:
                if not self.items:
                    return
                wait = self.next_try - time.time()
            if wait > 0:
                self.wake.clear()
                self.wake.wait(min(wait, 60))
                continue
            target = telemetry.endpoint()
            if self._paused() or not target or not self.busy.acquire(blocking=False):
                self.stopped.wait(5)
                continue
            try:
                with self.guard:
                    if not self.items:
                        return
                    entry = self.items[0]
                outcome = self._post(target, entry["body"])
                with self.guard:
                    if outcome in ("sent", "rejected"):
                        if self.items and self.items[0] is entry:
                            self.items.pop(0)
                            self._save()
                        self.failures = 0
                        self.next_try = time.time() + BETWEEN
                    else:
                        self.next_try = time.time() + outcome
                        self.failures += 1
                    pending = len(self.items)
            finally:
                self.busy.release()
            if outcome in ("sent", "rejected"):
                self.emit({"event": "feedback_outbox", "pending": pending})
