"""Error reports: what failed and where in the code, never what the user was doing.

Nothing is sent unless the user ticked the option in Settings, or pressed the button on the error
screen for that one error. Paths, account IDs, names and quoted values are removed first. The same
error is sent once a day at most, five different ones a day, and never during a match.
"""
import hashlib
import json
import os
import platform
import re
import secrets
import threading
import time
import traceback

import telemetry
from sco_brutal_plus.branding import VERSION

DEFAULTS = {"error_reports": False, "error_report_id": ""}
STATE_FILE = "error_reports.json"
PER_DAY = 5
MAX_DETAIL = 5000
CLIENT_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
CODE_FILE = re.compile(r"[A-Za-z0-9_.-]+\.(?:py|pyd|rs|js|dll|exe)$")
# Quoted parts of these messages are names from the code or damaged bytes, not user data.
SAFE_QUOTES = ("AttributeError", "TypeError", "NameError", "UnboundLocalError", "ImportError",
               "ModuleNotFoundError", "UnpicklingError")


def _path(match):
    name = re.split(r"[\\/]", match.group(0))[-1]
    return name if CODE_FILE.fullmatch(name) else "<path>"


def clean(text, names=(), quotes=False):
    """Remove everything that can identify a person or a game."""
    text = re.sub(r"[^\r\n'\"<>|*?]*\.SC2Replay", "<replay>", text, flags=re.I)
    text = re.sub(r"(?:\\\\\?\\)?[A-Za-z]:[\\/][^\r\n'\"<>|*?:]*|\\\\[^\s'\"]+", _path, text)
    text = re.sub(r"\d{1,2}-S2-\d-\d+", "<account>", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<mail>", text)
    if quotes:
        text = re.sub(r"'[^'\r\n]{3,}'|\"[^\"\r\n]{3,}\"", "'<value>'", text)
    for name in sorted({n for n in names if isinstance(n, str) and len(n) >= 3}, key=len, reverse=True):
        text = re.sub(re.escape(name), "<name>", text, flags=re.I)
    return text


def describe(exc, names=()):
    """(summary, detail, fingerprint) of an exception. Only code locations and the cleaned message."""
    frames, key, seen = [], [], set()
    current = exc
    while current is not None and id(current) not in seen and len(seen) < 4:
        seen.add(id(current))
        kind = type(current).__name__
        message = clean(str(current), names, quotes=kind not in SAFE_QUOTES)[:200]
        block = [f"{kind}: {message}".rstrip(": ")]
        for f in traceback.extract_tb(current.__traceback__)[-25:]:
            file = re.split(r"[\\/]", f.filename)[-1]
            block.append(f"  {file}:{f.lineno} {f.name}")
            key.append(f"{file}:{f.name}")
        key.append(kind)
        frames.append("\n".join(block))
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    detail = "\ncaused by ".join(frames)[:MAX_DETAIL]
    return frames[0].splitlines()[0][:300], detail, hashlib.sha256("|".join(key).encode()).hexdigest()[:32]


class Reporter:
    def __init__(self, engine):
        self.engine = engine
        self.guard = threading.Lock()
        self.pending = {}   # fingerprint -> report without identity
        self.sent = None    # {"day": ..., "seen": [...], "crash": {"path", "size"}}
        self.last = None    # shown on the error screen, may be sent by hand
        self.wake = threading.Event()
        self.stopped = threading.Event()
        self.worker = None
        self.wait_until = 0.0

    # ------------------------------------------------------------- collecting

    def _names(self):
        analysis, cfg = getattr(self.engine, "analysis", None), getattr(self.engine, "settings", {})
        names = set(getattr(analysis, "main_names", None) or ())
        main = cfg.get("main_names")
        names.update([main] if isinstance(main, str) else main or ())
        names.update(cfg.get("player_notes") or ())
        names.add(os.environ.get("USERNAME", ""))
        names.add(os.environ.get("COMPUTERNAME", ""))
        return names

    def capture(self, exc, source="engine"):
        """Never raises: this runs inside error handling."""
        try:
            self._add(source, *describe(exc, self._names()))
        except Exception:
            pass

    def _add(self, source, summary, detail, fingerprint):
        with self.guard:
            report = self.pending.setdefault(fingerprint, {
                "fingerprint": fingerprint, "source": source, "summary": summary, "detail": detail, "count": 0})
            report["count"] += 1
            self.last = fingerprint
            while len(self.pending) > 20:
                self.pending.pop(next(iter(self.pending)))
        self.kick()

    def check_crash(self, path):
        """Report a crash of the program window that happened since the last start."""
        try:
            size = os.path.getsize(path) if os.path.isfile(path) else 0
            with self.guard:
                self._load()
                mark = self.sent.get("crash") or {}
                start = mark.get("size", 0) if mark.get("path") == str(path) else 0
                if mark.get("path") == str(path) and start == size:
                    return
                self.sent["crash"] = {"path": str(path), "size": size}
                self._save()
            if size <= start:
                return
            with open(path, "rb") as stream:
                stream.seek(max(start, size - 65536))
                text = stream.read().decode("utf-8", "replace")
            block = text[text.rfind("=== PANIC"):] if "=== PANIC" in text else ""
            lines = [line.rstrip() for line in block.splitlines()[1:] if line.strip()][:80]
            if not lines:
                return
            detail = clean("\n".join(lines), self._names(), quotes=False)[:MAX_DETAIL]
            where = re.search(r"panicked at ([^\n]+)", detail)
            summary = ("Crash: " + (where.group(1) if where else detail.splitlines()[0]))[:300]
            self._add("app", summary, detail, hashlib.sha256(summary.encode()).hexdigest()[:32])
        except Exception:
            pass

    # ---------------------------------------------------------------- sending

    def _load(self):
        """Call with guard held."""
        if self.sent is None:
            try:
                with open(os.path.join(str(self.engine.data_dir), STATE_FILE), encoding="utf-8") as stream:
                    self.sent = json.load(stream)
            except (OSError, ValueError):
                self.sent = {}
            if not isinstance(self.sent, dict):
                self.sent = {}
        day = time.strftime("%Y-%m-%d", time.gmtime())
        if self.sent.get("day") != day or not isinstance(self.sent.get("seen"), list):
            self.sent.update(day=day, seen=[])

    def _save(self):
        path = os.path.join(str(self.engine.data_dir), STATE_FILE)
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as stream:
                json.dump(self.sent, stream)
            os.replace(path + ".tmp", path)
        except OSError:
            pass

    def _identity(self):
        with self.engine.lock:
            cfg = self.engine.settings
            value = cfg.get("error_report_id")
            if not isinstance(value, str) or not CLIENT_ID.fullmatch(value):
                value = cfg["error_report_id"] = secrets.token_hex(16)
                self.engine._write_settings_locked()
            return value

    def _next(self, only=None):
        with self.guard:
            self._load()
            for key, report in self.pending.items():
                if only is not None and key != only:
                    continue
                if key not in self.sent["seen"] and (only is not None or len(self.sent["seen"]) < PER_DAY):
                    return dict(report)
        return None

    def _send(self, report):
        """True when the service has it. Otherwise it stays pending."""
        target = telemetry.endpoint()
        if not target:
            return False
        body = dict(report, schema=1, client_id=self._identity(), app_version=VERSION,
                    language="zh" if self.engine.settings.get("language") == "zh" else "en",
                    os=f"Windows {platform.version()}"[:64])
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        code, reply = telemetry.post(target, "error", raw, lambda: True, timeout=8)
        self.engine._append_log(f"[error-report] {report['fingerprint'][:8]} HTTP {code}")
        if code == 429:
            self.wait_until = time.time() + max(60, min(int(reply.get("retry_after_s") or 3600), 86400))
            return False
        if code != 200 and code not in (400, 413):
            self.wait_until = time.time() + 1800
            return False
        with self.guard:
            self._load()
            self.sent["seen"].append(report["fingerprint"])
            self.pending.pop(report["fingerprint"], None)
            self._save()
        return code == 200

    def send_last(self):
        """The button on the error screen. Pressing it is the consent for this one report."""
        with self.guard:
            self._load()
            if self.last and self.last in self.sent["seen"]:
                return {"ok": True}
        report = self._next(self.last) if self.last else None
        if report is None:
            return {"ok": False}
        try:
            return {"ok": self._send(report)}
        except Exception as exc:
            self.engine._append_log("[error-report] " + type(exc).__name__)
            return {"ok": False}

    def kick(self):
        if not getattr(self.engine, "settings", {}).get("error_reports") or self.stopped.is_set():
            return
        with self.guard:
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._run, name="error-reports", daemon=True)
                self.worker.start()
        self.wake.set()

    def _paused(self):
        monitor = getattr(self.engine, "monitor", None)
        # Before the library has loaded there is no monitor to ask, and that failure matters most.
        return bool(monitor and monitor.started and (monitor.is_in_match() or monitor.upload_paused))

    def _run(self):
        while not self.stopped.is_set() and self.engine.settings.get("error_reports"):
            report = self._next()
            if report is None:
                return
            if self._paused() or time.time() < self.wait_until:
                self.stopped.wait(10)
                continue
            try:
                self._send(report)
            except Exception as exc:
                self.engine._append_log("[error-report] " + type(exc).__name__)
                self.wait_until = time.time() + 1800
            self.stopped.wait(2)

    def stop(self):
        self.stopped.set()
