"""Consent gates and durable v1 upload outbox. Never log payloads, IDs or response text."""
from datetime import datetime, timezone
import json
import os
import re
import secrets
import threading
import time
from urllib import error, parse, request

from sco_brutal_plus.branding import VERSION

BASE_URL = "https://api.cxlcoop.com"
BACKOFF = (60, 300, 1800, 86400)
MAX_BYTES = 256 * 1024
FLAGS = ("telemetry_asked", "telemetry_device", "telemetry_matches")
DEFAULTS = dict.fromkeys(FLAGS, False) | {
    "telemetry_install_id": "", "telemetry_secret": "", "telemetry_forget_pending": False,
}


def utc(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2)


def endpoint():
    """Exact loopback authority only for test hosts. Never inherit proxies there."""
    test = any(os.environ.get(k) == "1" for k in ("CXL_ISOLATED_TEST", "CXL_TELEMETRY_TEST"))
    url = os.environ.get("CXL_TELEMETRY_URL", "" if test else BASE_URL)
    if not url or re.search(r"[\s\\@?#]", url):
        return None
    try:
        parts = parse.urlsplit(url)
        if parts.path not in ("", "/") or not parts.hostname or parts.port == 0:
            return None
        local = re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", parts.netloc, re.I)
        if local and parts.scheme in ("http", "https"):
            # Pin the local alias to loopback, even with an unusual hosts file.
            return parts.scheme + "://" + parts.netloc.lower().replace("localhost", "127.0.0.1"), True
        if not test and parts.scheme == "https":
            return url.rstrip("/"), False
    except ValueError:
        pass
    return None


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(target, kind, raw, allowed, timeout=10):
    url, local = target
    handlers = [NoRedirect()]
    if local:
        handlers.append(request.ProxyHandler({}))
    opener = request.build_opener(*handlers)
    req = request.Request(url + "/v1/" + kind, data=raw, headers={
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "CXLCoopAnalyzer/" + VERSION,
    })
    if not allowed():
        return None
    try:
        response = opener.open(req, timeout=timeout)
    except error.HTTPError as exc:
        response = exc
    with response:
        try:
            value = json.loads(response.read(65536))
        except (ValueError, RecursionError):
            value = {}
        return response.code, value if isinstance(value, dict) else {}


def valid_identity(cfg):
    return all(isinstance(cfg.get(key), str) and re.fullmatch(pattern, cfg[key]) for key, pattern in (
        ("telemetry_install_id", "[a-f0-9]{32}"), ("telemetry_secret", "[a-f0-9]{64}")))


def normalize(cfg):
    for key in (*FLAGS, "telemetry_forget_pending"):
        cfg[key] = cfg.get(key) is True
    if not cfg["telemetry_asked"] or cfg["telemetry_forget_pending"]:
        cfg["telemetry_device"] = cfg["telemetry_matches"] = False


def patch_consent(cfg, patch):
    for key in FLAGS:
        if key in patch and isinstance(patch[key], bool):
            cfg[key] = patch[key]
    normalize(cfg)
    if cfg["telemetry_device"] or cfg["telemetry_matches"]:
        if not cfg.get("telemetry_install_id") and not cfg.get("telemetry_secret"):
            cfg["telemetry_install_id"] = secrets.token_hex(16)
            cfg["telemetry_secret"] = secrets.token_hex(32)


def due(done, row, service_fv=None):
    """Order in which a match is sent: 0 new or newly analyzed, 1 once more with added fields, None done.

    `done` holds False for a summary without full analysis, then the field version that the
    service confirmed. Releases before field versions saved True, which counts as version 1.
    `service_fv` is the version the service last named, None until it has answered.
    """
    sent = done.get(row["replay_hash"])
    if sent is None or (sent is False and row["full_analysis"]):
        return 0
    if row["full_analysis"] and isinstance(sent, int) and sent:
        wanted = row.get("fv", 1)
        if sent < (wanted if service_fv is None else min(wanted, service_fv)):
            return 1
    return None


def public_settings(cfg):
    return {k: v for k, v in cfg.items() if k != "telemetry_secret"}


class Outbox:
    """The replay DB holds pending records. Only acknowledgments and schedule go on disk.

    Mutations are serialized under engine.lock. One daemon performs all network I/O
    outside that lock. A pending erasure takes priority over all other operations.
    """
    def __init__(self, engine):
        self.e = engine
        self.path = engine.data_dir / "telemetry_v1.json"
        self.state = {}
        self.deleted = None
        self.hardware = None
        self.rows = None
        self.proof_version = 0
        # Deliberately not saved. An older service ends resending for this run, and the next
        # start finds out again with at most one batch.
        self.service_fv = None
        self.snapshots = {}
        self.preview_hash = None
        self.stopped = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.blocked = False
        try:
            if self.path.exists():
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if saved.get("id") == engine.settings.get("telemetry_install_id"):
                    self.state = saved
        except Exception:
            self.blocked = True
            self.log("queue unavailable")

    def log(self, message):
        self.e._append_log("[upload] " + message)

    def persist(self):
        self.state["id"] = self.e.settings.get("telemetry_install_id", "")
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self.state, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def changed(self):
        self.rows = None
        self.wake.set()

    def configure(self, previous=None):
        try:
            cfg = self.e.settings
            if previous:
                for kind in ("device", "matches"):
                    key = "telemetry_" + kind
                    if previous.get(key) and not cfg[key]:
                        self.snapshots.pop(kind, None)
                        self.state.pop(kind + "_retry", None)
                        if kind == "device":
                            self.state.pop("device_pending", None)
                            self.hardware = None
                        else:
                            self.preview_hash = None
                            self.rows = None
                        self.persist()
                    if cfg[key]:
                        self.deleted = None
            active = cfg["telemetry_device"] or cfg["telemetry_matches"] or cfg["telemetry_forget_pending"]
            if active and self.e.analysis is not None and endpoint() and not self.thread:
                self.thread = threading.Thread(target=self.run, name="upload-queue", daemon=True)
                self.thread.start()
            self.wake.set()
        except Exception:
            self.log("configuration unavailable")

    def stop(self):
        self.stopped.set()
        self.wake.set()

    def _pending(self, preview=False):
        if not preview and not self.e.settings["telemetry_matches"]:
            return []
        import telemetry_payload
        # The database worker can verify more recordings while a batch waits.
        # Rebuild pending summaries when new cached proofs become available.
        from sco_brutal_plus import replay_library
        version = replay_library.evidence(self.e.analysis).version if self.e.analysis is not None else 0
        if self.rows is None or self.proof_version != version:
            self.rows = telemetry_payload.matches(self.e)
            self.proof_version = version
        done = self.state.get("done", {})
        ranked = [(rank, m) for m in self.rows if (rank := due(done, m, self.service_fv)) is not None]
        return [m for _, m in sorted(ranked, key=lambda x: x[0])]  # stable: new games never wait for old ones

    def _invalid(self):
        cfg = self.e.settings
        return bool(self.state.get("invalid") or
                    ((cfg["telemetry_install_id"] or cfg["telemetry_secret"]) and not valid_identity(cfg)))

    def status(self):
        with self.e.lock:
            cfg = self.e.settings
            return dict(last_sent=self.state.get("last_sent"), pending=len(self._pending()),
                        invalid=self._invalid(), forget_pending=cfg["telemetry_forget_pending"],
                        deleted=self.deleted, **{k: cfg[k] for k in FLAGS})

    def _body(self, kind, now, rows=None, preview=False):
        import telemetry_payload
        cfg = self.e.settings
        en = cfg["language"] == "en"
        body = dict(schema=1, install_id=cfg["telemetry_install_id"] or
                    ("(generated on consent)" if en else "（同意后生成）"),
                    secret=(("(local key, hidden)" if en else "（本机密钥，不显示）")
                            if preview else cfg["telemetry_secret"]))
        if kind == "forget":
            return body
        snap = self.snapshots.get(kind)
        # Preserve the exact preview timestamp and values for this pending request.
        if not snap or now - snap[0] >= 300 or snap[1] != cfg["language"]:
            payload = (telemetry_payload.device(self.e, self.hardware or {}) if kind == "device"
                       else {"app_version": VERSION})
            snap = (now, cfg["language"], payload)
            self.snapshots[kind] = snap
        body["sent_at"] = utc(snap[0])
        body.update(snap[2])
        if kind == "matches":
            body["matches"] = rows
        return body

    def preview(self):
        with self.e.lock:
            # A new explicit preview takes a fresh snapshot (e.g. after a settings change).
            self.snapshots.clear()
            rows = self._pending(preview=True)
            now = time.time()
            self.preview_hash = rows[0]["replay_hash"] if rows else None
            result = dict(device=encode(self._body("device", now, preview=True)),
                          matches=encode(self._body("matches", now, rows[:1], True)) if rows else "",
                          pending=len(rows))
            if not self.e.settings["telemetry_matches"]:
                self.rows = None
            return result

    def _save(self, **patch):
        previous = self.e.settings.copy()
        self.e.settings.update(patch)
        try:
            self.e._write_settings_locked()
        except Exception:
            self.e.settings = previous
            raise

    def forget(self):
        with self.e.lock:
            # Commit the revocation and deletion intent together, even if offline.
            pending = bool(self.e.settings["telemetry_install_id"])
            self._save(telemetry_asked=True, telemetry_matches=False, telemetry_device=False,
                       telemetry_forget_pending=pending)
            self.hardware = self.rows = None
            self.snapshots.clear()
            self.preview_hash = None
            self.deleted = None
            self.state = {"last_sent": self.state.get("last_sent")} if pending else {}
            self.persist()
            self.blocked = False
            self.configure()
            return self.status()

    def _eligible(self, kind):
        cfg = self.e.settings
        if (self.stopped.is_set() or self.blocked or self._invalid() or not valid_identity(cfg)
                or not cfg["telemetry_asked"] or self.e.monitor.is_in_match()
                or getattr(self.e.monitor, "upload_paused", False)):
            return False
        if cfg["telemetry_forget_pending"]:
            return kind == "forget"
        if kind == "forget" or not cfg["telemetry_" + kind]:
            return False
        if kind == "device" and self.hardware is None and os.getenv("CXL_TELEMETRY_HOST") == "1":
            return False
        return True

    def _next(self, now):
        for kind in ("forget", "device", "matches"):
            if not self._eligible(kind):
                continue
            if self.state.get(kind + "_retry", [0])[0] > now:
                continue
            rows = None
            if kind == "device" and self.state.get("daily", {}).get(VERSION) == utc(now)[:10]:
                continue
            if kind == "matches":
                if now < self.state.get("next_batch", 0):
                    continue
                rows = self._pending()[:max(1, min(50, self.state.get("batch", 50)))]
                if not rows:
                    continue
                # Send the one-record preview as its own first request, byte for byte.
                if self.preview_hash == rows[0]["replay_hash"]:
                    rows = rows[:1]
            body = self._body(kind, now, rows)
            raw = encode(body).encode("utf-8")
            if kind == "matches":
                # A restart must also respect the inter-batch delay.
                self.state["next_batch"] = now + 5
                self.persist()
            elif kind == "device":
                # Durable intent only. Rebuild from local data after a restart so the
                # outbox never contains account names, hardware details or the key.
                self.state["device_pending"] = VERSION
                self.persist()
            return kind, body, raw
        return None

    def _finish(self, kind, body, code, reply, now):
        cfg = self.e.settings
        if cfg["telemetry_install_id"] != body["install_id"] or (kind != "forget" and cfg["telemetry_forget_pending"]):
            return
        retry = kind + "_retry"
        attempts = self.state.pop(retry, [0, 0])[1]
        self.snapshots.pop(kind, None)
        if kind == "matches":
            self.preview_hash = None
            self.state["next_batch"] = now + 5
        rows = body.get("matches", [])
        success = code == 200 and reply.get("ok") is True
        rejects = set()
        if success and kind == "matches":
            rejects = {r.get("replay_hash") for r in reply.get("rejected", []) if isinstance(r, dict)}
            accepted, duplicates = reply.get("accepted"), reply.get("duplicates")
            success = (all(type(n) is int and n >= 0 for n in (accepted, duplicates))
                       and rejects <= {r["replay_hash"] for r in rows}
                       and accepted + duplicates + len(rejects) == len(rows))
        if success and kind == "forget" and isinstance(reply.get("deleted"), dict):
            self._save(telemetry_install_id="", telemetry_secret="", telemetry_forget_pending=False)
            self.deleted = {k: v for k, v in reply["deleted"].items()
                            if k in ("devices", "match_sources", "matches", "accounts")
                            and type(v) is int and v >= 0}
            self.state = {}
        elif (success and kind != "forget") or code == 400 or (code == 413 and len(rows) <= 1):
            if success:
                self.state["last_sent"] = utc(now)
            else:
                self.log(f"{kind} discarded HTTP {code}")
            if kind == "device":
                self.state.pop("device_pending", None)
                self.state.setdefault("daily", {})[VERSION] = utc(now)[:10]
            elif kind == "matches":
                if rejects:
                    self.log(f"matches rejected count={len(rejects)}")
                if success:
                    # A service from before field versions ignores the added fields and names none.
                    fv = reply.get("fv")
                    self.service_fv = fv if type(fv) is int and fv > 0 else 1
                done = self.state.setdefault("done", {})
                for row in rows:
                    h = row["replay_hash"]
                    done[h] = ("discarded" if not success or h in rejects
                               else row["full_analysis"] and min(row.get("fv", 1), self.service_fv))
            else:
                self._save(telemetry_forget_pending=False)
                self.state["invalid"] = True
        elif code == 401:
            self.state["invalid"] = True
            self.log("credentials invalid HTTP 401")
        elif code == 413:
            self.state["batch"] = max(1, len(rows) // 2)
            self.log("matches split HTTP 413")
        elif kind == "forget" or cfg["telemetry_" + kind]:
            delay = reply.get("retry_after_s") if code == 429 else None
            if type(delay) is not int or delay <= 0:
                delay = BACKOFF[min(attempts, len(BACKOFF) - 1)]
                attempts += 1
            self.state[retry] = [now + delay, attempts]
            self.log(f"{kind} retry HTTP {code} in {delay}s")
        self.persist()

    def tick(self):
        target = endpoint()
        if not target:
            return
        with self.e.lock:
            job = self._next(time.time())
        if not job:
            return
        kind, body, raw = job

        def allowed():
            with self.e.lock:
                return self._eligible(kind) and self.e.settings["telemetry_install_id"] == body["install_id"]

        try:
            result = (413, {}) if len(raw) > MAX_BYTES else post(target, kind, raw, allowed)
        except Exception:
            result = (0, {})
        if result is not None:
            with self.e.lock:
                self._finish(kind, body, *result, time.time())

    def run(self):
        while not self.stopped.is_set():
            self.wake.clear()
            try:
                self.tick()
            except Exception:
                self.log("queue processing failed")
                self.wake.wait(60)
            self.wake.wait(0.5)
