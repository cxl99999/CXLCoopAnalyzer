"""Headless ports of the 3 legacy hidden features (config-file only, zero UI entries):
1. Web Upload (Aommaster / starcraft2coop.com replay uploader via `aom_account` + `aom_secret_key`)
2. Twitch Chat Bot (`twitchbot` dict in Settings.json, headless stdlib IRC client)
3. Fast Expand Hints (`fast_expand` bool in Settings.json; upstream starcraft2coop.com/images/assistant/*
   images are HTTP 404, so keeps safely disabled when no local images exist and logs a clear reason)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

DEFAULT_TWITCHBOT_CONFIG = {
    "channel_name": "",
    "bot_name": "",
    "bot_oauth": "",
    "bank_locations": {},
    "responses": {},
    "greetings": {},
    "banned_mutators": [],
    "banned_units": [],
    "host": "irc.twitch.tv",
    "port": 6667,
    "auto_start": False,
}

# Upstream FastExpand supported maps & commanders (preserved for config compatibility)
FAST_EXPAND_MAPS = {
    "Chain of Ascension",
    "Malwarfare",
    "Miner Evacuation",
    "Part and Parcel",
    "The Vermillion Problem",
}
FAST_EXPAND_COMMANDERS = ("Alarak", "Karax", "Mengsk")
FAST_EXPAND_UPSTREAM_BASE = "https://starcraft2coop.com/images/assistant/"
AOM_UPLOAD_ENDPOINT = "https://starcraft2coop.com/scripts/assistant/replay.php"


# ---------------------------------------------------------------------------
# 1. Web Upload (Aommaster / starcraft2coop.com)
# ---------------------------------------------------------------------------
def build_aom_upload_request(file_path: str, account: str, secret_key: str) -> tuple[str, bytes, str]:
    """Build multipart/form-data payload matching upstream MainFunctions.upload_to_aom."""
    qs = urllib.parse.urlencode({"username": account, "secretkey": secret_key})
    url = f"{AOM_UPLOAD_ENDPOINT}?{qs}"
    boundary = f"----CXLCoopBoundary{uuid.uuid4().hex}"
    fname = os.path.basename(file_path)
    raw_file = Path(file_path).read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{fname}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8") + raw_file + f"\r\n--{boundary}--\r\n".encode("utf-8")
    content_type = f"multipart/form-data; boundary={boundary}"
    return url, body, content_type


def upload_to_aom(
    file_path: str,
    replay_dict: dict,
    settings: dict,
    log_fn=None,
    dry_run: bool = False,
) -> dict:
    """Upload a newly played co-op replay to starcraft2coop.com when aom_account & aom_secret_key are set."""
    account = (settings.get("aom_account") or "").strip()
    secret = (settings.get("aom_secret_key") or "").strip()
    if not account or not secret:
        return {"attempted": False, "enabled": False, "reason": "credentials_not_configured"}

    if not file_path or not os.path.isfile(file_path):
        return {"attempted": False, "enabled": True, "response": "Not valid replay for upload", "reason": "file_missing"}

    parser_info = replay_dict.get("parser") if isinstance(replay_dict.get("parser"), dict) else {}
    is_blizzard = parser_info.get("isBlizzard", True)
    if "[MM]" in file_path or not is_blizzard or not replay_dict.get("map_name"):
        return {"attempted": False, "enabled": True, "response": "Not valid replay for upload", "reason": "not_blizzard_coop"}

    url, body, content_type = build_aom_upload_request(file_path, account, secret)
    if dry_run:
        if log_fn:
            log_fn(f"aom_upload.dry_run file={os.path.basename(file_path)} bytes={len(body)}")
        return {
            "attempted": True,
            "enabled": True,
            "dry_run": True,
            "endpoint": AOM_UPLOAD_ENDPOINT,
            "payload_bytes": len(body),
            "response": "Dry-run ready",
        }

    try:
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": content_type,
                "User-Agent": "CXLCoopAnalyzer/2026.12.22.4",
            },
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            text = resp.read().decode("utf-8", errors="replace").strip()
        if log_fn:
            log_fn(f"aom_upload.response status={resp.status} body={text[:120]}")
        return {"attempted": True, "enabled": True, "response": text or "Success"}
    except Exception as exc:
        if log_fn:
            log_fn(f"aom_upload.error err={exc}")
        return {"attempted": True, "enabled": True, "response": "Error", "error": str(exc)}


# ---------------------------------------------------------------------------
# 2. Fast Expand Hints (graceful disabled handler while upstream images are 404)
# ---------------------------------------------------------------------------
class FastExpandManager:
    """Preserves the `fast_expand` config key while gracefully staying disabled when images are unavailable."""

    def __init__(self, data_dir: Path, log_fn=None):
        self.data_dir = data_dir
        self.log_fn = log_fn
        self.enabled_in_config = False
        self.active = False
        self.disabled_reason = "disabled_in_settings"
        self.local_images_dir = data_dir / "fast_expand_images"
        self._logged_missing = False

    def configure(self, settings: dict) -> dict:
        self.enabled_in_config = bool(settings.get("fast_expand", False))
        local_imgs = []
        if self.local_images_dir.is_dir():
            local_imgs = [
                p.name for p in self.local_images_dir.iterdir()
                if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
            ]

        if not self.enabled_in_config:
            self.active = False
            self.disabled_reason = "disabled_in_settings"
        elif local_imgs:
            self.active = True
            self.disabled_reason = ""
        else:
            self.active = False
            self.disabled_reason = (
                f"upstream_images_404 ({FAST_EXPAND_UPSTREAM_BASE}) and no local images in {self.local_images_dir}"
            )
            if self.log_fn and not self._logged_missing:
                self._logged_missing = True
                self.log_fn(
                    f"fast_expand.disabled_no_images upstream={FAST_EXPAND_UPSTREAM_BASE} (HTTP 404)"
                )
        return self.status()

    def status(self) -> dict:
        return {
            "enabled_in_config": self.enabled_in_config,
            "active": self.active,
            "disabled_reason": self.disabled_reason,
            "upstream_url_status": "404_unavailable",
            "supported_maps": sorted(FAST_EXPAND_MAPS),
            "supported_commanders": list(FAST_EXPAND_COMMANDERS),
        }


# ---------------------------------------------------------------------------
# 3. Headless Twitch Chat Bot (config-file only, zero UI)
# ---------------------------------------------------------------------------
class TwitchBotManager:
    """Minimal headless Twitch IRC bot preserving Settings.json `twitchbot` schema."""

    def __init__(self, log_fn=None):
        self.log_fn = log_fn
        self.lock = threading.RLock()
        self.config: dict = dict(DEFAULT_TWITCHBOT_CONFIG)
        self.running = False
        self.connected = False
        self.last_error = ""
        self.last_replay_summary = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None

    def configure(self, settings: dict) -> dict:
        raw = settings.get("twitchbot") if isinstance(settings.get("twitchbot"), dict) else {}
        merged = dict(DEFAULT_TWITCHBOT_CONFIG)
        merged.update(raw)
        with self.lock:
            self.config = merged
            has_creds = bool(
                str(merged.get("channel_name") or "").strip()
                and str(merged.get("bot_name") or "").strip()
                and str(merged.get("bot_oauth") or "").strip()
            )
            want_start = bool(merged.get("auto_start")) and has_creds
            if want_start and not self.running:
                self._start_locked()
            elif not want_start and self.running:
                self._stop_locked()
        return self.status()

    def update_last_replay(self, event: dict) -> None:
        if not isinstance(event, dict):
            return
        m = event.get("map_name") or ""
        c1 = event.get("mainCommander") or ""
        c2 = event.get("allyCommander") or ""
        res = event.get("result") or ""
        muts = ", ".join(event.get("mutators") or [])
        summary = f"{m} ({res}) | {c1} + {c2}" + (f" | Mutators: {muts}" if muts else "")
        with self.lock:
            self.last_replay_summary = summary

    def handle_command(self, text: str) -> str | None:
        cmd = (text or "").strip().lower()
        with self.lock:
            responses = self.config.get("responses") or {}
            if cmd in responses and isinstance(responses[cmd], str):
                return responses[cmd]
            if cmd in ("!last", "!game", "!map", "!mutators") and self.last_replay_summary:
                return self.last_replay_summary
        return None

    def _start_locked(self) -> None:
        self._stop.clear()
        self.running = True
        self.last_error = ""
        self._thread = threading.Thread(target=self._run_loop, name="twitch-bot-irc", daemon=True)
        self._thread.start()
        if self.log_fn:
            self.log_fn(
                f"twitchbot.started host={self.config.get('host')} port={self.config.get('port')} "
                f"channel={self.config.get('channel_name')}"
            )

    def _stop_locked(self) -> None:
        self._stop.set()
        self.running = False
        self.connected = False
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def stop(self) -> None:
        with self.lock:
            self._stop_locked()

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            with self.lock:
                host = str(self.config.get("host") or "irc.twitch.tv").strip()
                port = int(self.config.get("port") or 6667)
                nick = str(self.config.get("bot_name") or "").strip().lower()
                oauth = str(self.config.get("bot_oauth") or "").strip()
                channel = str(self.config.get("channel_name") or "").strip().lower().lstrip("#")
            if not (host and nick and oauth and channel):
                break
            token = oauth if oauth.startswith("oauth:") else f"oauth:{oauth}"
            try:
                sock = socket.create_connection((host, port), timeout=10.0)
                sock.settimeout(5.0)
                with self.lock:
                    self._sock = sock
                    self.connected = True
                    self.last_error = ""
                sock.sendall(f"PASS {token}\r\nNICK {nick}\r\nJOIN #{channel}\r\n".encode("utf-8"))
                buf = ""
                while not self._stop.is_set():
                    try:
                        chunk = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="replace")
                    while "\r\n" in buf:
                        line, buf = buf.split("\r\n", 1)
                        if line.startswith("PING"):
                            sock.sendall(b"PONG :tmi.twitch.tv\r\n")
                        elif "PRIVMSG #" in line:
                            msg = line.split("PRIVMSG #", 1)[1]
                            if " :" in msg:
                                text = msg.split(" :", 1)[1]
                                reply = self.handle_command(text)
                                if reply:
                                    sock.sendall(f"PRIVMSG #{channel} :{reply}\r\n".encode("utf-8"))
            except Exception as exc:
                with self.lock:
                    self.connected = False
                    self.last_error = str(exc)
                if self.log_fn:
                    self.log_fn(f"twitchbot.reconnect err={exc}")
                self._stop.wait(10.0)
            finally:
                with self.lock:
                    self.connected = False
                    if self._sock is not None:
                        try:
                            self._sock.close()
                        except OSError:
                            pass
                        self._sock = None

    def status(self) -> dict:
        with self.lock:
            has_creds = bool(
                str(self.config.get("channel_name") or "").strip()
                and str(self.config.get("bot_name") or "").strip()
                and str(self.config.get("bot_oauth") or "").strip()
            )
            return {
                "auto_start": bool(self.config.get("auto_start")),
                "credentials_configured": has_creds,
                "running": self.running,
                "connected": self.connected,
                "host": self.config.get("host"),
                "port": self.config.get("port"),
                "last_error": self.last_error,
            }
