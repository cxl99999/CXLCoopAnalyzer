"""Read only the latest release tag. No updater, credentials or remote links."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
import threading
from urllib import error, request

from sco_brutal_plus.branding import VERSION

DEFAULTS = {"update_check": True, "update_last_check": "", "update_latest": ""}
LATEST = "https://api.github.com/repos/cxl99999/CXLCoopAnalyzer/releases/latest"
LIMIT = 256 * 1024
TIMEOUT = 10
TAG = re.compile(r"v?\d{4}\.\d{1,2}\.\d{1,2}(?:\.\d{1,3})?", re.ASCII)


def version_key(tag):
    if not isinstance(tag, str) or not TAG.fullmatch(tag):
        raise ValueError("invalid tag")
    parts = tuple(map(int, tag.removeprefix("v").split(".")))
    return parts if len(parts) == 4 else parts + (0,)


def cached(settings):
    latest = settings.get("update_latest")
    return latest.removeprefix("v") if isinstance(latest, str) and TAG.fullmatch(latest) else ""


def fresh(settings):
    try:
        checked = datetime.fromisoformat(settings["update_last_check"].replace("Z", "+00:00"))
        return timedelta() <= datetime.now(timezone.utc) - checked < timedelta(days=1)
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
        return False


def endpoint():
    # The host passes CXL_TELEMETRY_TEST for QA, bench and gate-c sidecars.
    if not any(os.getenv(k) == "1" for k in ("CXL_ISOLATED_TEST", "CXL_TELEMETRY_TEST")):
        return LATEST
    url = os.getenv("CXL_UPDATE_URL", "")
    match = re.fullmatch(r"https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?"
                         r"(?:/[a-z0-9._~/-]*)?", url, re.I | re.ASCII)
    if not match or not 0 < int(match[1] or 80) <= 65535:
        return None
    return re.sub(r"(?i)^((?:http|https)://)localhost", r"\g<1>127.0.0.1", url)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch():
    url = endpoint()
    if not url:
        raise PermissionError("isolated")
    handlers = [NoRedirect()]
    if url != LATEST:
        handlers.append(request.ProxyHandler({}))
    req = request.Request(url, headers={"User-Agent": "CXLCoopAnalyzer/" + VERSION,
                                        "Accept": "application/vnd.github+json"})
    with request.build_opener(*handlers).open(req, timeout=TIMEOUT) as response:
        if response.status != 200:
            raise ValueError("unexpected status")
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise OverflowError("response too large")
    obj = json.loads(data)
    tag = obj.get("tag_name") if isinstance(obj, dict) else None
    version_key(tag)
    return tag.removeprefix("v")


class Checker:
    def __init__(self, engine, emit):
        self.engine = engine
        self.emit = emit
        self.stopped = threading.Event()
        self.serial = threading.Lock()
        self.started = False
        self.manual_requested = False

    def start(self, manual):
        # Commands arrive serially over stdin. A manual check supersedes a
        # deferred startup check, but never waits for the game to finish.
        if manual:
            self.manual_requested = True
        else:
            with self.engine.lock:
                cfg = self.engine.settings
                if not cfg["update_check"]:
                    return
                # The timestamp limits network traffic, not the lifetime of a notice.
                latest = cached(cfg)
                if latest:
                    self._result(False, latest)
                    if fresh(cfg):
                        return
                if self.started or self.manual_requested:
                    return
                self.started = True
        threading.Thread(target=self._run, args=(manual,), name="update-check", daemon=True).start()

    def _run(self, manual):
        while not self.stopped.is_set():
            with self.serial:
                try:
                    if manual:
                        self._check(True)
                        return
                    with self.engine.lock:
                        if self.manual_requested or not self.engine.settings["update_check"]:
                            # Cancelled while waiting for idle. No request was spent.
                            self.started = False
                            return
                    monitor = self.engine.monitor
                    if not (monitor.is_in_match() or monitor.upload_paused):
                        self._check(False)
                        return
                except Exception as exc:
                    reason = type(exc).__name__
                    if isinstance(exc, error.HTTPError):
                        reason = f"HTTP {exc.code}"
                        exc.close()
                    self.engine._append_log("[update] " + reason)
                    with self.engine.lock:
                        self._result(manual, cached(self.engine.settings), ok=False)
                    return
            self.stopped.wait(1)  # Leave the lock free for manual checks.

    def _check(self, manual):
        if self.stopped.is_set():
            return
        latest = fetch()
        with self.engine.lock:
            if self.stopped.is_set():
                return
            cfg = self.engine.settings
            old = cfg["update_latest"], cfg["update_last_check"]
            cfg["update_latest"] = latest
            cfg["update_last_check"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            try:
                self.engine._write_settings_locked()
            except Exception:
                cfg["update_latest"], cfg["update_last_check"] = old
                raise
        self._result(manual, latest)

    def _result(self, manual, latest, ok=True):
        if not self.stopped.is_set():
            self.emit({"event": "update_result", "manual": manual, "ok": ok,
                       "newer": bool(latest) and version_key(latest) > version_key(VERSION),
                       "latest": latest})
