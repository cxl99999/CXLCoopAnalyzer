"""CXL Coop Analyzer — Headless Python 3.11 Sidecar (stdio JSON-Lines IPC).

Reuses upstream SCOFunctions and sco_brutal_plus (with verbatim seed_factors.py)
without PyQt5/QtWebEngine. Uses %LOCALAPPDATA%\\CXLCoopAnalyzer\\ (after verified
first-launch backup of any existing v35 data) and never modifies user replay folders.
"""
import argparse
import base64
from collections import deque
from itertools import islice
import ctypes
from ctypes import wintypes
import faulthandler
import hashlib
import http.client
import json
import os
from pathlib import Path
import pickle
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse

# Preserve real stdout exclusively for NDJSON IPC; redirect print() to stderr
# so upstream MLogging / s2protocol prints never corrupt IPC framing.
IPC_OUT = sys.stdout
sys.stdout = sys.stderr
IPC_LOCK = threading.Lock()

SIDECAR_DIR = Path(__file__).resolve().parent
if str(SIDECAR_DIR) not in sys.path:
    sys.path.insert(0, str(SIDECAR_DIR))

from hidden_features import (
    DEFAULT_TWITCHBOT_CONFIG,
    FastExpandManager,
    TwitchBotManager,
    upload_to_aom,
)
import error_reports
import feedback
import telemetry
import update_check


def send_json(obj: dict) -> None:
    line = json.dumps(obj, ensure_ascii=False, default=str)
    with IPC_LOCK:
        IPC_OUT.write(line + "\n")
        IPC_OUT.flush()


def default_data_dir() -> Path:
    for env_key in ("CXL_DATA_DIR", "CXL_WV2_DATA_DIR"):
        override = os.environ.get(env_key, "").strip()
        if override:
            return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if not local_app_data:
        buf = ctypes.create_unicode_buffer(260)
        if os.name == "nt" and not ctypes.windll.shell32.SHGetFolderPathW(None, 28, None, 0, buf):
            local_app_data = buf.value
        else:
            local_app_data = str(Path.home() / "AppData" / "Local")
    return Path(local_app_data) / "CXLCoopAnalyzer"


default_dev_data_dir = default_data_dir


def default_desktop_dir() -> Path:
    override = os.environ.get("CXL_WV2_SCREENSHOT_DIR", "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 16
        if not ctypes.windll.shell32.SHGetFolderPathW(None, 16, None, 0, buf) and buf.value:
            return Path(buf.value)
    return Path.home() / "Desktop"


def watch_parent_pid(pid: int) -> None:
    if os.name != "nt" or not pid or pid <= 0:
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    handle = kernel.OpenProcess(0x00100000 | 0x1000, False, pid)
    if not handle:
        os._exit(0)

    def created_ts(proc_handle):
        c, e, k, u = (wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(proc_handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            return None
        return (c.dwHighDateTime << 32) | c.dwLowDateTime

    p_created = created_ts(handle)
    s_created = created_ts(kernel.GetCurrentProcess())
    if p_created is not None and s_created is not None and p_created > s_created:
        kernel.CloseHandle(handle)
        os._exit(0)

    def _wait():
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
        kernel.CloseHandle(handle)
        os._exit(0)

    threading.Thread(target=_wait, name="parent-lifetime-watchdog", daemon=True).start()


def _own_handles(values):
    from ally_summary import ACCOUNT_HANDLE
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(h for h in values if isinstance(h, str) and ACCOUNT_HANDLE.fullmatch(h)))


SAFE_SETTINGS_KEYS = {
    *feedback.DEFAULTS,
    *error_reports.DEFAULTS,
    *update_check.DEFAULTS,
    *telemetry.DEFAULTS,
    "account_folder",
    "language",
    "language_chosen",
    "quick_start_shown",
    "ui_font_percent",
    "dark_theme",
    "start_with_windows",
    "start_minimized",
    "minimize_to_tray",
    "enable_logging",
    "show_session",
    "show_player_winrates",
    "show_ally_level",
    "ally_card_details",
    "own_handles",
    "not_own_handles",
    "fast_expand",
    "show_mutator_details",
    "hide_overlay_masteries",
    "force_hide_overlay",
    "overlay_transitions",
    "color_player1",
    "color_player2",
    "color_amon",
    "color_mastery",
    "duration",
    "monitor",
    "width",
    "height",
    "right_offset",
    "top_offset",
    "show_charts",
    "charts",
    "show_games_without_replay",
    "hotkey_show/hide",
    "hotkey_show",
    "hotkey_hide",
    "hotkey_newer",
    "hotkey_older",
    "hotkey_winrates",
    "overlay_opacity",
    "overlay_scale_auto",
    "overlay_scale",
    "overlay_click_through",
    "screenshot_folder",
    "full_analysis_atstart",
    "auto_backfill_kills",
    "replay_check_interval",
    "player_notes",
    "main_names",
    "selected_replay",
    # Hidden legacy feature keys (config-file only, zero UI)
    "aom_account",
    "aom_secret_key",
    "show_twitch_tab",
    "twitchbot",
}

# v35 Round 31 defaults: Ctrl+\ for Show/Hide, all other hotkeys unset; P1 #00BB00, P2 #FFFF00.
DEFAULT_SETTINGS = {
    **feedback.DEFAULTS,
    **error_reports.DEFAULTS,
    **update_check.DEFAULTS,
    **telemetry.DEFAULTS,
    "account_folder": None,
    "language": "en",
    "language_chosen": False,
    "quick_start_shown": False,
    "ui_font_percent": 100,
    "dark_theme": True,
    "start_with_windows": False,
    "start_minimized": False,
    "minimize_to_tray": True,
    "enable_logging": True,
    "show_session": True,
    "show_player_winrates": True,
    "show_ally_level": True,
    "ally_card_details": False,
    "own_handles": [],
    "not_own_handles": [],
    "fast_expand": False,
    "show_mutator_details": False,
    "hide_overlay_masteries": False,
    "force_hide_overlay": False,
    "overlay_transitions": "always",
    "color_player1": "#00BB00",
    "color_player2": "#FFFF00",
    "color_amon": "#FF4B3E",
    "color_mastery": "#FFDC87",
    "duration": 60,
    "monitor": 1,
    "width": 0.72,
    "height": 1.0,
    "right_offset": 0,
    "top_offset": 0,
    "show_charts": True,
    "charts": {
        "army": True,
        "supply": True,
        "kills": True,
        "collection_rate": True,
        "minerals": False,
        "vespene": False,
        "resources": False,
    },
    "show_games_without_replay": False,
    "hotkey_show/hide": "Ctrl+\\",
    "hotkey_show": None,
    "hotkey_hide": None,
    "hotkey_newer": None,
    "hotkey_older": None,
    "hotkey_winrates": None,
    "overlay_opacity": 0.85,
    "overlay_scale_auto": True,
    "overlay_scale": 100,
    "overlay_click_through": True,
    "screenshot_folder": None,
    "full_analysis_atstart": False,
    "auto_backfill_kills": True,
    "replay_check_interval": 2,
    "player_notes": {},
    "aom_account": None,
    "aom_secret_key": None,
    "show_twitch_tab": False,
    "twitchbot": dict(DEFAULT_TWITCHBOT_CONFIG),
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _is_plain_file(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    is_link = stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)
    return not is_link and stat.S_ISREG(info.st_mode)


def bootstrap_data_dir(data_dir: Path, allow_import: bool = True) -> dict:
    """Prepare production data dir.

    When launched by CXLCoopAnalyzer.exe, Rust already creates and SHA-256 verifies
    `<name>.v35_backup_YYYYMMDD_HHMMSS` and writes `.cxl_v2_takeover.json`.
    If sidecar is launched standalone against an unbacked existing directory, perform
    the same one-time SHA-256 verified backup here before creating any files.
    """
    marker = data_dir / ".cxl_v2_takeover.json"
    info = {"backed_up": False, "already_done": marker.is_file(), "backup_dir": None, "file_count": 0}

    if not marker.is_file():
        if data_dir.is_dir():
            rel_files = []
            for root, _dirs, files in os.walk(data_dir):
                for fn in files:
                    p = Path(root) / fn
                    if _is_plain_file(p):
                        rel_files.append(p.relative_to(data_dir))
            if rel_files and allow_import:
                ts = time.strftime("%Y%m%d_%H%M%S", time.localtime())
                bk_dir = data_dir.parent / f"{data_dir.name}.v35_backup_{ts}"
                idx = 2
                while bk_dir.exists():
                    bk_dir = data_dir.parent / f"{data_dir.name}.v35_backup_{ts}_{idx}"
                    idx += 1
                bk_dir.mkdir(parents=True, exist_ok=True)
                total_bytes = 0
                for rel in sorted(rel_files):
                    src = data_dir / rel
                    dst = bk_dir / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    if _sha256_file(src) != _sha256_file(dst):
                        raise RuntimeError(f"Backup SHA-256 verification failed for {rel}")
                    total_bytes += src.stat().st_size
                info = {
                    "version": "2026.12.26.2",
                    "backed_up": True,
                    "backup_dir": str(bk_dir),
                    "timestamp": ts,
                    "file_count": len(rel_files),
                    "total_bytes": total_bytes,
                    "verified_sha256": True,
                }
                marker.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            else:
                data_dir.mkdir(parents=True, exist_ok=True)
                info = {
                    "version": "2026.12.26.2",
                    "backed_up": False,
                    "reason": "fresh_install",
                    "timestamp": time.strftime("%Y%m%d_%H%M%S", time.localtime()),
                    "file_count": 0,
                    "total_bytes": 0,
                    "verified_sha256": True,
                }
                marker.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            data_dir.mkdir(parents=True, exist_ok=True)
            info = {
                "version": "2026.12.26.2",
                "backed_up": False,
                "reason": "fresh_install",
                "timestamp": time.strftime("%Y%m%d_%H%M%S", time.localtime()),
                "file_count": 0,
                "total_bytes": 0,
                "verified_sha256": True,
            }
            marker.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        try:
            info = json.loads(marker.read_text(encoding="utf-8"))
        except Exception:
            pass

    (data_dir / "data").mkdir(parents=True, exist_ok=True)
    (data_dir / "screenshots").mkdir(parents=True, exist_ok=True)

    settings_path = data_dir / "Settings.json"
    if not settings_path.exists():
        cfg = dict(DEFAULT_SETTINGS)
        cfg["charts"] = dict(DEFAULT_SETTINGS["charts"])
        cfg["twitchbot"] = dict(DEFAULT_TWITCHBOT_CONFIG)
        cfg["player_notes"] = {}
        cfg["screenshot_folder"] = str(default_desktop_dir())
        settings_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info


def log_dir(data_dir: Path) -> Path:
    """The host picks the folder (next to the EXE when it can be written)."""
    chosen = os.environ.get("CXL_LOG_DIR", "").strip()
    return Path(chosen) if chosen and os.path.isdir(chosen) else data_dir


def backup_ally_cache(data_dir: Path) -> None:
    """Verify the original caches before any writer can persist player metrics."""
    marker = data_dir / ".ally_metrics_v1.json"
    if marker.is_file():
        return
    sources = [data_dir / name for name in (
        "cache_overall_stats", "cache_overall_stats_history", "cache_replay_factor_evidence.json"
    ) if (data_dir / name).is_file()]
    manifest = {}
    if sources:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        backup = data_dir.with_name(f"{data_dir.name}.ally_backup_{stamp}_{os.getpid()}")
        backup.mkdir()
        for src in sources:
            dest = backup / src.name
            digest = _sha256_file(src)
            shutil.copy2(src, dest)
            if digest != _sha256_file(dest) or digest != _sha256_file(src):
                raise OSError(f"Ally cache backup verification failed: {src.name}")
            manifest[src.name] = digest
    pending = marker.with_suffix(".tmp")
    pending.write_text(json.dumps({"backup": backup.name if sources else None, "sha256": manifest}), encoding="utf-8")
    os.replace(pending, marker)


def sc2_game_url() -> str | None:
    if os.environ.get("CXL_ISOLATED_TEST") != "1":
        return "http://127.0.0.1:6119/game"
    # No implicit access to the real game client during isolated runs.
    url = os.environ.get("CXL_SC2_CLIENT_API", "").rstrip("/")
    match = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})", url)
    if match and 0 < int(match[1]) < 65536 and int(match[1]) != 6119:
        return url + "/game"
    return None


class ReplayMonitor:
    """Real-time SC2 Accounts replay watcher + read-only localhost:6119 game-state watcher.

    Strictly read-only on replay folders and SC2 local HTTP API: never launches,
    injects into, or modifies StarCraft II.
    """

    def __init__(self, engine: "SidecarEngine"):
        self.engine = engine
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.watch_dir: str = ""
        self.seen_files: set[str] = set()
        self._attempts: dict[str, tuple[tuple, int]] = {}
        self._offline: dict[str, tuple] = {}
        self.detected_count: int = 0
        self.last_detected_file: str = ""
        self.last_detected_time: float = 0.0
        self.started: bool = False
        self.game_url = sc2_game_url()
        self.sc2_api_enabled: bool = bool(self.game_url) and os.environ.get("CXL_WV2_DISABLE_SC2_API", "0") != "1"
        # Do not dispatch a background parse before the first client poll.
        self.in_match: bool = self.sc2_api_enabled
        self.upload_paused = self.sc2_api_enabled
        self.startup_files = {}
        self._watch_thread: threading.Thread | None = None
        self._game_thread: threading.Thread | None = None

    def is_in_match(self) -> bool:
        if os.environ.get("CXL_TEST_SC2_IN_MATCH", "").strip() == "1":
            return True
        return self.in_match

    def set_watch_dir(self, folder: str) -> dict:
        from sco_brutal_plus.replay_files import file_stamp, replay_entries
        norm = os.path.normpath(folder) if folder else ""
        with self.engine.lock:
            with self.lock:
                self.watch_dir = norm
                self.startup_files = {path: file_stamp(info) for path, info in replay_entries(norm)}
                self.seen_files = set(self.startup_files)
                self._attempts.clear()
                self._offline.clear()
                seen_n = len(self.seen_files)
            if self.started:
                self.engine.backfill.replace_folder(norm)
        return self.status() | {"baseline_files": seen_n}

    def start(self, initial_dir: str) -> None:
        with self.lock:
            if self.started:
                return
            self.started = True
            env_watch = os.environ.get("CXL_WV2_WATCH_DIR", "").strip()
            target = os.path.normpath(env_watch) if env_watch else (os.path.normpath(initial_dir) if initial_dir else "")
            self.watch_dir = target
            # A single snapshot separates offline imports from the live watcher.
            from sco_brutal_plus.replay_files import file_stamp, replay_entries
            self.startup_files = {path: file_stamp(info) for path, info in replay_entries(target)}
            self.seen_files = set(self.startup_files)

        self._watch_thread = threading.Thread(
            target=self._watch_loop, name="replay-dir-monitor", daemon=True
        )
        self._watch_thread.start()

        if self.sc2_api_enabled:
            self._game_thread = threading.Thread(
                target=self._sc2_api_loop, name="sc2-local-api-monitor", daemon=True
            )
            self._game_thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def status(self) -> dict:
        with self.lock:
            return {
                "running": self.started and not self.stop_event.is_set(),
                "watch_dir": self.watch_dir,
                "seen_count": len(self.seen_files),
                "detected_count": self.detected_count,
                "last_detected_time": self.last_detected_time,
                "sc2_api_enabled": self.sc2_api_enabled,
                "session_games": dict(self.engine.session_games),
            }

    def _poll_interval(self) -> float:
        env_ms = os.environ.get("CXL_WV2_WATCH_POLL_MS", "").strip()
        if env_ms:
            try:
                return max(0.15, min(5.0, int(env_ms) / 1000.0))
            except ValueError:
                pass
        val = self.engine.settings.get("replay_check_interval", 2)
        try:
            return max(0.5, min(10.0, float(val)))
        except (TypeError, ValueError):
            return 2.0

    LIVE_WINDOW_SECONDS = 120
    MAX_FILE_ATTEMPTS = 4

    def _watch_loop(self) -> None:
        while not self.stop_event.is_set():
            with self.lock:
                folder = self.watch_dir
            if folder:
                self._poll_files(folder)
            self.stop_event.wait(self._poll_interval())

    def _poll_files(self, folder: str) -> None:
        from sco_brutal_plus.replay_files import file_stamp, replay_entries
        files = [(path, file_stamp(info)) for path, info in replay_entries(folder)]
        with self.lock:
            if folder != self.watch_dir:
                return
            pending = []
            for path, stamp in files:
                if path in self.seen_files or self._offline.get(path) == stamp:
                    continue
                previous, count = self._attempts.get(path, (None, 0))
                if previous != stamp:
                    count = 0
                if count < self.MAX_FILE_ATTEMPTS:
                    pending.append((path, stamp, count))

        # One shared stability interval, even for a large batch copied by a sync client.
        if not pending or self.stop_event.wait(0.15):
            return
        detected_at = time.time()
        for path, stamp, count in sorted(pending, key=lambda item: item[1][1], reverse=True):
            if self.stop_event.is_set() or folder != self.watch_dir:
                return
            payload = False
            offline = False
            try:
                if stamp[0] and file_stamp(os.stat(path)) == stamp:
                    offline = detected_at - stamp[1] / 1e9 > self.LIVE_WINDOW_SECONDS
                    if offline:
                        payload = self.engine.backfill.enqueue_old_file(folder, path, stamp)
                        if not payload:
                            # The worker may still own an older stamp for this path.
                            # Poll again after it drains, without spending a parse retry.
                            continue
                    else:
                        payload = self.engine.ingest_new_replay(path)
            except Exception as exc:
                self.engine._append_log(f"Replay monitor attempt {count + 1} failed: {type(exc).__name__}")
            with self.lock:
                if folder != self.watch_dir:
                    return
                if not payload:
                    # Re-arm even an exhausted retry budget when the writer changes the file.
                    self._attempts[path] = (stamp, count + 1)
                    continue
                self._attempts.pop(path, None)
                if offline:
                    self._offline[path] = stamp
                    continue
                self.seen_files.add(path)
                if isinstance(payload, dict):
                    self.detected_count += 1
                    self.last_detected_file = path
                    self.last_detected_time = time.time()
            if isinstance(payload, dict):
                send_json(payload)

    def _set_in_match(self, active: bool) -> None:
        if self.in_match != active:
            self.in_match = active
            with self.engine.backfill.cond:
                self.engine.backfill.cond.notify_all()

    CLIENT_POLL_SECONDS = 1.0
    IDLE_CONFIRMATIONS = 3
    IDLE_SECONDS = 5.0

    def _read_client(self, path: str) -> dict:
        # Windows loopback can take >2 s to report connection refused. Keep
        # reads short once connected: an unresponsive client may be loading.
        port = urllib.parse.urlsplit(self.game_url).port
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3.0)
        try:
            conn.connect()
            conn.sock.settimeout(1.0)
            conn.request("GET", path)
            with conn.getresponse() as response:
                if response.status != 200:
                    raise ValueError("Unexpected client API status")
                data = json.load(response)
                if not isinstance(data, dict):
                    raise ValueError("Invalid client API response")
                return data
        finally:
            conn.close()

    def _sc2_sample(self, watching_replay: bool):
        """Only /ui distinguishes a live match from a stale /game in the lobby."""
        try:
            screens = self._read_client("/ui").get("activeScreens")
        except ConnectionRefusedError:
            return "idle", None
        if not isinstance(screens, list) or not all(isinstance(s, str) for s in screens):
            raise ValueError("Invalid activeScreens")
        loading = any("ScreenLoading" in screen for screen in screens)
        if screens and not loading:
            return "idle", None
        self.upload_paused = True

        try:
            game = self._read_client("/game")
        except (http.client.HTTPException, OSError, ValueError):
            # A missing auxiliary reply is not evidence that playback ended.
            # A fresh loading screen still takes precedence.
            if watching_replay and not loading:
                return "replay", None
            return ("loading" if loading else "playing"), None
        if game.get("isReplay") is True:
            return "replay", None
        return ("loading" if loading else "playing"), game

    def _sc2_api_loop(self) -> None:
        """Debounce background work separately from immediate popup eligibility."""
        idle_since = 0.0
        idle_samples = 0
        roster = last_time = None
        notified = False
        watching_replay = False
        while not self.stop_event.is_set():
            try:
                state, game = self._sc2_sample(watching_replay)
                watching_replay = state == "replay"
                if state == "idle":
                    if not idle_samples:
                        idle_since = time.monotonic()
                    idle_samples += 1
                    if (idle_samples >= self.IDLE_CONFIRMATIONS
                            and time.monotonic() - idle_since >= self.IDLE_SECONDS):
                        self._set_in_match(False)
                        self.upload_paused = False
                else:
                    idle_samples = 0
                    self._set_in_match(state != "replay")

                # Stop considering old /game data immediately, including on
                # ScreenUserProfile and the loading screen shown on exit.
                if state != "playing":
                    roster = last_time = None
                    continue
                if not game or game.get("isReplay") is not False:
                    continue

                players = game.get("players") or []
                if len(players) <= 2 or all(p.get("type") == "user" for p in players):
                    continue
                # Ignore ordering and result changes (especially early exits).
                current = frozenset((p.get("id"), p.get("name"), p.get("type")) for p in players)
                clock = float(game.get("displayTime") or 0)
                if current != roster or last_time is None or clock < last_time:
                    roster, last_time = current, clock
                    notified = False
                    continue
                advanced = clock > last_time and clock > 0
                last_time = clock
                if notified or not advanced:
                    continue
                if not self.engine.settings.get("show_player_winrates", True):
                    self.engine._no_ally_summary("not_started")
                    continue
                payload = self.engine.build_live_ally_winrates(players)
                if payload:
                    send_json({"event": "player_winrates", "data": payload})
                    notified = True
            except (http.client.HTTPException, OSError, ValueError, TypeError, AttributeError):
                # Neither a timeout nor a malformed reply confirms a lobby or
                # starts a new match. Preserve pause state and notification.
                self.upload_paused = True
                idle_samples = 0
            except Exception as exc:
                self.upload_paused = True
                idle_samples = 0
                self.engine._append_log(f"Client poll failed: {type(exc).__name__}")
            finally:
                self.stop_event.wait(self.CLIENT_POLL_SECONDS)


class BackfillCoordinator:
    """Single low-priority worker for offline imports and missing kill data / ally metrics (newest first),
    supports instant priority preemption when a user selects a game, pauses while SC2 is in match,
    saves cache atomically every N replays, and exits cleanly with zero residue."""

    SAVE_BATCH_SIZE = 5
    SCAN_BATCH_SIZE = 32

    def __init__(self, engine: "SidecarEngine"):
        self.engine = engine
        self.cond = threading.Condition()
        self.stop_flag = False
        self.full_slot = False
        self.enabled = True
        self.priority_queue: deque[str] = deque()
        self.bg_queue: deque[str] = deque()
        self.queued_hashes: set[str] = set()
        self.attempted_hashes: set[str] = set()
        self.done_count = 0
        self.total_count = 0
        self.running = False
        self.paused_in_match = False
        self.worker_proc: subprocess.Popen | None = None
        self.worker_pid: int | None = None
        self._thread: threading.Thread | None = None
        self._unsaved_changes = 0
        self._started_at = 0.0
        self._elapsed_s = 0.0
        self.scan_queue = deque()
        self.scan_total = 0
        self.generation = 0
        self.selected_root = None
        self.pending_imports = []
        self.startup_queue = deque()
        self.startup_total = self.startup_done = self.startup_added = 0
        self.startup_failed = 0
        self.startup_retries = 0

    def enqueue_old_file(self, folder: str, path: str, stamp: tuple) -> bool:
        """Let the offline worker inspect late syncs without producing a live result."""
        with self.engine.lock, self.cond:
            if self.stop_flag or folder != self.engine.monitor.watch_dir:
                return False
            # Never disturb the prefix currently being inspected by the worker.
            if (path in self.engine.monitor._offline
                    and any(queued == path for queued, _ in self.scan_queue)):
                return False
            self.scan_queue.append((path, stamp))
            self.scan_total += 1
            self.cond.notify_all()
            return True

    def _offline_files(self):
        """Exclude known paths and unchanged non-co-op files without opening replay bodies."""
        from sco_brutal_plus.database import normalized
        store = self.engine.store
        from sco_brutal_plus.replay_files import file_status
        current = {normalized(r.file): r.date for r in self.engine.analysis.ReplayDataAll}
        paths = {r.hash: r.file for r in self.engine.analysis.ReplayDataAll}
        for path, stamp in self.engine.monitor.startup_files.items():
            key = normalized(path)
            cached = store.hash_cache.get(key)
            if cached and cached[0] == stamp:
                if cached[1] in store.skip_hashes or store.rejected_files.get(key) == cached:
                    continue
                old_path = paths.get(cached[1])
                if old_path and (normalized(old_path) == key or file_status(old_path) != "missing"):
                    continue
            elif not cached and current.get(key) == time.strftime(
                    "%Y:%m:%d:%H:%M:%S", time.localtime(stamp[1] / 1e9)):
                continue
            yield path, stamp

    def _reset_scan_locked(self):
        self.generation += 1
        self.startup_queue.clear()
        self.startup_total = self.startup_done = self.startup_added = 0
        self.startup_failed = self.startup_retries = 0
        self.scan_queue = deque(sorted(self._offline_files(), key=lambda item: item[1][1], reverse=True))
        self.scan_total = len(self.scan_queue)
        self.engine.monitor.startup_files.clear()

    def replace_folder(self, folder):
        # Caller holds engine.lock. In-flight worker replies carry the old generation.
        from sco_brutal_plus.database import normalized
        if self._unsaved_changes:
            self._flush_cache()
        self.selected_root = normalized(folder).rstrip(os.sep) + os.sep if folder else ""
        analysis = self.engine.analysis
        self.engine._project_folder(folder, analysis.ReplayDataAll + getattr(analysis, "_inactive_replays", []))
        with self.cond:
            self._reset_scan_locked()
            self.priority_queue.clear()
            self.bg_queue.clear()
            self.queued_hashes.clear()
            self.attempted_hashes.clear()
            self.total_count = self.done_count = 0
            self._populate_bg_queue_locked()
            self.cond.notify_all()
            self._emit_progress(self._status_locked())
        self.engine._start_factor_refresh()

    def start_initial(self) -> None:
        with self.cond:
            self._reset_scan_locked()
            self.enabled = bool(self.engine.settings.get("auto_backfill_kills", True))
            self._populate_bg_queue_locked()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run_loop, name="kill-backfill-coord", daemon=True)
                self._thread.start()
            self.cond.notify_all()

    def set_enabled(self, enabled: bool) -> dict:
        with self.engine.lock, self.cond:
            self.enabled = bool(enabled)
            if self.enabled:
                self._populate_bg_queue_locked()
            self.cond.notify_all()
            st = self._status_locked()
        self._emit_progress(st)
        return st

    def prioritize(self, replay_hash: str) -> bool:
        if not replay_hash:
            return False
        target = self.engine._resolve_backfill_target(replay_hash)
        if not target:
            return False
        with self.cond:
            # Manual selection can still fill missing kills when auto-fill is off.
            # Do not start metrics-only work on every selection in that mode.
            if not self.enabled and not self.engine._record_missing_kills(target[2]):
                return False
            self.attempted_hashes.discard(replay_hash)
            if replay_hash in self.priority_queue:
                return True
            try:
                self.bg_queue.remove(replay_hash)
            except ValueError:
                pass
            self.priority_queue.appendleft(replay_hash)
            self.queued_hashes.add(replay_hash)
            if self.total_count == 0 or self.done_count >= self.total_count:
                self.total_count = self.done_count + len(self.priority_queue) + len(self.bg_queue)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run_loop, name="kill-backfill-coord", daemon=True)
                self._thread.start()
            self.cond.notify_all()
            return True

    def _populate_bg_queue_locked(self) -> None:
        missing = self.engine._list_backfill_candidates()
        added = 0
        for h in missing:
            if h not in self.queued_hashes and h not in self.attempted_hashes:
                self.bg_queue.append(h)
                self.queued_hashes.add(h)
                added += 1
        pending = len(self.priority_queue) + len(self.bg_queue)
        if pending > 0:
            if self.done_count >= self.total_count:
                self.done_count = 0
                self.total_count = pending
                self._started_at = time.monotonic()
            else:
                self.total_count = max(self.total_count, self.done_count + pending)
        elif added == 0 and not self.running:
            self.done_count = 0
            self.total_count = 0

    def _ensure_worker(self) -> subprocess.Popen | None:
        if self.worker_proc is not None and self.worker_proc.poll() is None:
            return self.worker_proc
        self._shutdown_worker()
        worker_py = SIDECAR_DIR / "backfill_worker.py"
        if not worker_py.is_file():
            return None
        flags = 0
        if os.name == "nt":
            # CREATE_NO_WINDOW (0x08000000) | BELOW_NORMAL_PRIORITY_CLASS (0x00004000)
            flags = 0x08000000 | 0x00004000
        proc = subprocess.Popen(
            [
                sys.executable, "-B", "-I", "-X", "utf8", "-u",
                str(worker_py),
                "--parent-pid", str(os.getpid()),
                "--data-dir", str(self.engine.data_dir),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            cwd=str(SIDECAR_DIR),
            text=True,
            encoding="utf-8",
            creationflags=flags,
        )
        rdy = proc.stdout.readline()
        if not rdy:
            try:
                proc.terminate()
            except Exception:
                pass
            return None
        self.worker_proc = proc
        self.worker_pid = proc.pid
        return proc

    def _shutdown_worker(self) -> None:
        proc = self.worker_proc
        self.worker_proc = None
        self.worker_pid = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
                proc.stdin.close()
                proc.wait(timeout=3.0)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                pass

    def stop(self) -> None:
        with self.cond:
            self.stop_flag = True
            self.cond.notify_all()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=4.0)
        self._shutdown_worker()
        if self._unsaved_changes > 0:
            self._flush_cache()

    def _flush_cache(self) -> None:
        with self.engine.lock:
            if not self._unsaved_changes:
                return
            try:
                self.engine._refresh_ally_index(refresh_accounts=bool(self.pending_imports))
                self.engine.analysis.save_cache()
                self._unsaved_changes = 0
            except Exception as exc:
                self.engine._append_log(f"Backfill save error: {type(exc).__name__}")
            if self.pending_imports:
                try:
                    self.engine._publish_offline_batch(self.pending_imports)
                except Exception as exc:
                    self.engine._append_log(f"Offline batch notification failed: {type(exc).__name__}")
                else:
                    self.pending_imports.clear()

    def _status_locked(self) -> dict:
        bg_rem = len(self.bg_queue) if self.enabled else 0
        rem = len(self.priority_queue) + bg_rem
        return {
            "enabled": self.enabled,
            "running": self.running,
            "paused_in_match": self.paused_in_match,
            "startup_scanning": bool(self.scan_queue),
            "scan_total": self.scan_total,
            "scan_done": self.scan_total - len(self.scan_queue),
            "startup_total": self.startup_total,
            "startup_done": self.startup_done,
            "startup_remaining": self.startup_total - self.startup_done,
            "startup_added": self.startup_added,
            "startup_failed": self.startup_failed,
            "done": self.done_count,
            "total": self.total_count,
            "remaining": rem,
            "worker_pid": self.worker_pid,
            "elapsed_s": round(self._elapsed_s, 2),
        }

    def status(self) -> dict:
        with self.cond:
            return self._status_locked()

    def _emit_progress(self, st: dict) -> None:
        send_json({"event": "backfill_progress", **st})

    def _request(self, request):
        proc = self._ensure_worker()
        if not proc:
            raise OSError("Backfill worker unavailable")
        try:
            proc.stdin.write(json.dumps(request) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        except (OSError, ValueError):
            self._shutdown_worker()
            raise

    def _scan_batch(self, generation, entries):
        from sco_brutal_plus.database import normalized
        response = self._request({"cmd": "inspect", "entries": list(entries.items())})
        with self.engine.lock:
            if generation != self.generation:
                return
            store = self.engine.store
            accepted = []
            rebound = False
            failures = len(entries) - len(response["found"])
            for path, digest, coop in response["found"]:
                key = normalized(path)
                entry = (entries[path], digest)
                store.hash_cache[key] = entry
                store.rejected_files.pop(key, None)
                if coop is None or "[MM]" in path:
                    store.rejected_files[key] = entry
                    failures += 1
                elif coop:
                    if self.engine._rebind_missing_file(path, digest):
                        rebound = True
                    elif digest not in self.engine.analysis.parsed_replays:
                        accepted.append((path, digest))
                else:
                    store.skip_hashes.add(digest)
            with self.cond:
                for _ in entries:
                    self.scan_queue.popleft()
                self.startup_queue.extend(accepted)
                self.startup_total += len(accepted)
                self.startup_failed += failures
                finished = not self.scan_queue
            if finished or accepted or failures:
                store.save_manifest()
            if rebound or (finished and not accepted):
                self._flush_cache()
            self._emit_progress(self.status())

    def _import_one(self, generation, path, digest):
        from sco_brutal_plus.database import normalized
        from sco_brutal_plus.replay_files import file_stamp
        with self.engine.lock:
            if generation != self.generation:
                return
            handles = sorted(self.engine.analysis.main_handles)
            claimed = self.engine._claim_new_replay(digest)
        try:
            response = self._request({"cmd": "analyze", "file": path, "handles": handles}) if claimed else None
            with self.engine.lock:
                if generation != self.generation:
                    return
                added = False
                if claimed:
                    store = self.engine.store
                    key = normalized(path)
                    stamp, _ = store.hash_cache[key]
                    if response.get("ok") and response.get("hash") == digest:
                        record = pickle.loads(base64.b64decode(response["record_b64"]))
                        added = self.engine._commit_offline_replay(record)
                    if added:
                        self.pending_imports.append(record)
                        self._unsaved_changes += 1
                    elif response.get("error") != "file_missing":
                        # A changed or temporarily inaccessible file gets another chance.
                        try:
                            if file_stamp(os.stat(path)) == stamp:
                                store.rejected_files[key] = (stamp, digest)
                                store.save_manifest()
                        except OSError:
                            pass
                with self.cond:
                    self.startup_queue.popleft()
                    self.startup_done += 1
                    self.startup_added += int(added)
                    self.startup_failed += int(claimed and not added)
                    finished = not self.startup_queue
                if self._unsaved_changes >= self.SAVE_BATCH_SIZE or finished:
                    self._flush_cache()
                self._emit_progress(self.status())
        finally:
            if claimed:
                self.engine._release_new_replay(digest)

    def reserve_full_analysis(self, generation: int) -> bool:
        """Share the dispatcher, giving imports and explicit selections priority between files."""
        with self.cond:
            while not self.stop_flag and not self.engine.full_analysis_stop.is_set() and generation == self.generation:
                if not (self.running or self.priority_queue or self.scan_queue or self.startup_queue
                        or self.engine.monitor.is_in_match()):
                    self.full_slot = True
                    return True
                self.cond.wait(timeout=0.5)
            return False

    def _run_loop(self) -> None:
        while True:
            with self.cond:
                while not self.stop_flag:
                    if self.full_slot:
                        self.cond.wait()
                        continue
                    has_prio = bool(self.priority_queue)
                    has_bg = self.enabled and bool(self.bg_queue) and not getattr(self.engine, "full_analysis_running", False)
                    if has_prio or has_bg or self.scan_queue or self.startup_queue:
                        break
                    was_running = self.running
                    self.running = False
                    self.cond.notify_all()
                    self.paused_in_match = False
                    if self._started_at > 0 and was_running:
                        self._elapsed_s = time.monotonic() - self._started_at
                    st_idle = self._status_locked()
                    if was_running:
                        self.cond.release()
                        try:
                            if self._unsaved_changes > 0:
                                self._flush_cache()
                            self._shutdown_worker()
                            self._emit_progress(st_idle)
                        finally:
                            self.cond.acquire()
                    self.cond.wait(timeout=1.5)
                if self.stop_flag:
                    break

                # Let an in-flight unit finish. Do not dispatch more work during loading or play.
                in_match = self.engine.monitor.is_in_match()
                if in_match:
                    if not self.paused_in_match:
                        self.paused_in_match = True
                        self.running = False
                        st_p = self._status_locked()
                        self.cond.release()
                        try:
                            if self._unsaved_changes > 0:
                                self._flush_cache()
                            self._emit_progress(st_p)
                        finally:
                            self.cond.acquire()
                    self.cond.wait(timeout=2.0)
                    continue

                self.paused_in_match = False
                is_prio = bool(self.priority_queue)
                generation = self.generation
                # Drain each newest-first batch before inspecting older files.
                candidate = self.startup_queue[0] if not is_prio and self.startup_queue else None
                entries = (dict(islice(self.scan_queue, self.SCAN_BATCH_SIZE))
                           if not candidate and not is_prio else {})
                offline = bool(candidate or entries)
                if not offline:
                    rhash = self.priority_queue.popleft() if is_prio else self.bg_queue.popleft()
                    self.queued_hashes.discard(rhash)
                if not self.running:
                    self.running = True
                    if self._started_at == 0.0:
                        self._started_at = time.monotonic()
                    st_start = self._status_locked()
                else:
                    st_start = None

            if st_start is not None:
                self._emit_progress(st_start)

            if offline:
                try:
                    if candidate:
                        self._import_one(generation, *candidate)
                    else:
                        self._scan_batch(generation, entries)
                    self.startup_retries = 0
                except Exception as exc:
                    # One bad file or a crashed worker must not starve normal backfill.
                    self.engine._append_log(f"Offline import error: {type(exc).__name__}")
                    with self.cond:
                        if generation != self.generation:
                            continue
                        if isinstance(exc, (OSError, ValueError)) and self.startup_retries < 2:
                            self.startup_retries += 1
                            self.cond.wait(timeout=1.0)
                            continue
                        self.startup_retries = 0
                        if candidate and self.startup_queue:
                            self.startup_queue.popleft()
                            self.startup_done += 1
                            self.startup_failed += 1
                        elif entries:
                            for _ in entries:
                                self.scan_queue.popleft()
                            self.startup_failed += len(entries)
                    self._emit_progress(self.status())
                continue

            # Resolve file path & handles
            info = self.engine._resolve_backfill_target(rhash)
            if not info:
                with self.cond:
                    self.attempted_hashes.add(rhash)
                    self.done_count = min(self.total_count, self.done_count + 1)
                    st = self._status_locked()
                self._emit_progress(st)
                continue

            fp, handles, original = info
            try:
                resp = self._request({"cmd": "analyze", "file": fp, "handles": sorted(handles)})
            except (OSError, ValueError):
                with self.cond:
                    if generation != self.generation:
                        continue
                    if is_prio:
                        self.priority_queue.appendleft(rhash)
                    else:
                        self.bg_queue.appendleft(rhash)
                    self.queued_hashes.add(rhash)
                    self.running = False
                time.sleep(1.0)
                continue

            with self.cond:
                if generation != self.generation:
                    continue
                self.attempted_hashes.add(rhash)

            if resp.get("ok") and resp.get("record_b64"):
                try:
                    formatted = pickle.loads(base64.b64decode(resp["record_b64"]))
                    with self.engine.lock:
                        if generation != self.generation:
                            continue
                        if self.engine._record_missing_kills(original):
                            updated_row = self.engine._commit_formatted_record(formatted, expected_hash=rhash)
                            changed = updated_row is not None
                        else:
                            updated_row = None
                            changed = self.engine._merge_performance(original, formatted)
                        if changed:
                            self._unsaved_changes += 1
                        if updated_row is not None:
                            send_json({
                                "event": "game_updated",
                                "hash": updated_row["hash"],
                                "prev_hash": rhash,
                                "replay": updated_row,
                            })
                        if self._unsaved_changes >= self.SAVE_BATCH_SIZE:
                            self._flush_cache()
                except Exception:
                    pass

            with self.cond:
                self.done_count = min(self.total_count, self.done_count + 1)
                if self._started_at > 0:
                    self._elapsed_s = time.monotonic() - self._started_at
                st = self._status_locked()
            self._emit_progress(st)

        if self._unsaved_changes > 0:
            self._flush_cache()
        self._shutdown_worker()


class SidecarEngine:
    def __init__(self, data_dir: Path, allow_import: bool = True):
        self.data_dir = data_dir.resolve()
        self.import_info = bootstrap_data_dir(self.data_dir, allow_import=allow_import)
        self.lock = threading.RLock()
        self.analysis = None
        self.store = None
        self.factor_index = None
        self.catalog = {}
        self.weekly_signatures = {}
        self.weekly_titles_zh = {}
        self.session_games = {"Victory": 0, "Defeat": 0}
        self._incoming_hashes = set()
        self.ally_index = None
        self._self_comparison_requested = False
        self.last_ally_playerdata = None
        self.last_ally_reason = "not_started"
        self._live_slots = None
        self.full_analysis_running = False
        self.full_analysis_stop = threading.Event()
        self.full_analysis_status_text = ""
        self._extra_settings: dict = {}
        self.settings = self._load_settings()
        self._configure_upstream_paths()
        self._init_catalogs()
        self.fast_expand_mgr = FastExpandManager(self.data_dir, log_fn=self._append_log)
        self.twitch_bot = TwitchBotManager(log_fn=self._append_log)
        self.fast_expand_mgr.configure(self.settings)
        self.twitch_bot.configure(self.settings)
        self.monitor = ReplayMonitor(self)
        self.backfill = BackfillCoordinator(self)
        self.upload = telemetry.Outbox(self)
        self.updates = update_check.Checker(self, send_json)
        self.feedback = feedback.Sender(self, send_json)
        self.errors = error_reports.Reporter(self)

    def _append_log(self, line: str) -> None:
        if not getattr(self, "settings", {}).get("enable_logging", True):
            return
        try:
            with (log_dir(self.data_dir) / "Logs.txt").open("a", encoding="utf-8") as f:
                f.write(f"SIDECAR {time.strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()} {line}\n")
        except OSError:
            pass

    def _configure_upstream_paths(self):
        from SCOFunctions import MFilePath, MLogging
        from sco_brutal_plus import data_paths

        data_dir = self.data_dir
        MLogging.Logger.file_path = str(log_dir(data_dir) / "sidecar_sco.log")
        self._sync_logging()

        def _true_path(name: str) -> str:
            rel = Path(name)
            return str(data_dir / rel)

        def _inner_path(name: str) -> str:
            p = Path(name)
            if p.is_absolute():
                return str(p)
            return str(SIDECAR_DIR / p)

        MFilePath.truePath = _true_path
        MFilePath.innerPath = _inner_path
        data_paths.state_root.cache_clear()
        data_paths.state_root = lambda: data_dir

    def _init_catalogs(self):
        cat_path = SIDECAR_DIR / "sco_brutal_plus" / "catalog.json"
        if cat_path.is_file():
            items = json.loads(cat_path.read_text(encoding="utf-8"))
            self.catalog = {item["id"]: item for item in items if isinstance(item, dict) and "id" in item}
        from SCOFunctions.SC2Dictionaries import weekly_mutations
        sigs = {}
        for name, row in weekly_mutations.items():
            key = (row["map"], frozenset(row["mutators"]))
            sigs[key] = "" if key in sigs else name
        self.weekly_signatures = sigs

        # Optional weekly zh title table (used when stamping scoWeeklyTitle on auto overlay events)
        weekly_json = SIDECAR_DIR.parent / "ui" / "assets" / "layouts" / "weekly_names.json"
        if weekly_json.is_file():
            try:
                self.weekly_titles_zh = json.loads(weekly_json.read_text(encoding="utf-8")).get("titles", {})
            except Exception:
                self.weekly_titles_zh = {}

    def _sync_logging(self):
        from SCOFunctions import MLogging
        MLogging.Logger.LOGGING = bool(self.settings.get("enable_logging", True))

    def _read_settings(self, path: Path) -> dict:
        self._settings_readonly = False
        try:
            try:
                raw = path.read_bytes()
            except FileNotFoundError:
                return {}
            try:
                loaded = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(loaded, dict):
                    raise ValueError("Expected a settings object")
                return loaded
            except (ValueError, RecursionError) as exc:
                # Preserve the exact bytes before allowing any defaults to be saved.
                stamp = time.strftime("%Y%m%d_%H%M%S")
                backup = path.with_name(f"{path.name}.corrupt_{stamp}_{time.time_ns()}")
                with backup.open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                self._append_log(f"Invalid Settings.json ({type(exc).__name__}), preserved as {backup.name}")
        except OSError as exc:
            self._settings_readonly = True
            self._append_log(f"Settings.json read or backup failed ({type(exc).__name__}), writes disabled")
        return {}

    def _load_settings(self) -> dict:
        settings_path = self.data_dir / "Settings.json"
        cfg = dict(DEFAULT_SETTINGS)
        cfg["charts"] = dict(DEFAULT_SETTINGS["charts"])
        cfg["twitchbot"] = dict(DEFAULT_TWITCHBOT_CONFIG)
        cfg["player_notes"] = {}
        cfg["screenshot_folder"] = str(default_desktop_dir())
        extra = {}
        loaded = self._read_settings(settings_path)
        for k, v in loaded.items():
            if k in SAFE_SETTINGS_KEYS:
                if k == "charts" and isinstance(v, dict):
                    cfg["charts"].update(v)
                elif k == "twitchbot" and isinstance(v, dict):
                    tb = dict(DEFAULT_TWITCHBOT_CONFIG)
                    tb.update(v)
                    cfg["twitchbot"] = tb
                elif k == "player_notes" and isinstance(v, dict):
                    cfg["player_notes"] = {
                        str(nk): str(nv)
                        for nk, nv in v.items()
                        if nk and isinstance(nv, str)
                    }
                elif k.startswith("hotkey_") and v == "":
                    cfg[k] = None
                else:
                    cfg[k] = v
            else:
                # Preserve unknown/legacy v35 Qt keys untouched on disk
                extra[k] = v
        # Fallback font scale conversion if ui_font_percent was absent in older Settings.json
        if "ui_font_percent" not in loaded and isinstance(loaded.get("font_scale"), (int, float)):
            pct = int(round(float(loaded["font_scale"]) * 100))
            cfg["ui_font_percent"] = max(80, min(150, pct))
        self._extra_settings = extra
        # Legacy settings (including v35) already contain the user's choice.
        valid_language = loaded.get("language") in ("en", "zh")
        cfg["language"] = "zh" if loaded.get("language") == "zh" else "en"
        cfg["language_chosen"] = valid_language and loaded.get("language_chosen", True) is True
        if valid_language and "language_chosen" not in loaded:
            try:
                self._write_settings_file({**loaded, "language_chosen": True})
            except (OSError, ValueError):
                self._append_log("Could not persist language preference migration")
        cfg["own_handles"] = _own_handles(cfg.get("own_handles"))
        cfg["not_own_handles"] = _own_handles(cfg.get("not_own_handles"))
        telemetry.normalize(cfg)
        cfg["update_check"] = cfg["update_check"] is True
        ss = cfg.get("screenshot_folder")
        if not ss or not os.path.isdir(str(ss)):
            cfg["screenshot_folder"] = str(default_desktop_dir())
        return cfg

    def _write_settings_locked(self) -> None:
        self._write_settings_file({**self._extra_settings, **self.settings})

    def _write_settings_file(self, out: dict) -> None:
        if getattr(self, "_settings_readonly", False):
            raise OSError("Cannot read or back up Settings.json. 请检查原设置文件和目录权限。")
        path = self.data_dir / "Settings.json"
        tmp = path.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            stream.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)

    def save_settings(self, patch: dict) -> dict:
        with self.lock:
            # Values below are replaced, including copied nested dictionaries.
            # A failed write must not leak a new binding into a later save.
            previous = self.settings.copy()
            account_changed = False
            for k, v in (patch or {}).items():
                if k in ("language", "language_chosen"):
                    if k == "language" and v in ("en", "zh"):
                        self.settings.update(language=v, language_chosen=True)
                    continue
                if k in update_check.DEFAULTS:
                    if k == "update_check" and isinstance(v, bool):
                        self.settings[k] = v
                    continue  # Only the checker writes its success cache.
                if k in telemetry.DEFAULTS:
                    continue  # Only typed consent changes can affect upload settings.
                if k in error_reports.DEFAULTS:
                    if k == "error_reports" and isinstance(v, bool):
                        self.settings[k] = v
                    continue
                if k in feedback.DEFAULTS:
                    continue  # Generated on the first feedback; never set from the UI.
                if k in SAFE_SETTINGS_KEYS:
                    if k == "account_folder" and v != self.settings.get("account_folder"):
                        account_changed = True
                    if k == "charts" and isinstance(v, dict):
                        cur = dict(self.settings.get("charts") or DEFAULT_SETTINGS["charts"])
                        cur.update(v)
                        self.settings["charts"] = cur
                    elif k == "twitchbot" and isinstance(v, dict):
                        cur = dict(self.settings.get("twitchbot") or DEFAULT_TWITCHBOT_CONFIG)
                        cur.update(v)
                        self.settings["twitchbot"] = cur
                    elif k in ("own_handles", "not_own_handles"):
                        self.settings[k] = _own_handles(v)
                    elif k == "player_notes" and isinstance(v, dict):
                        self.settings["player_notes"] = {
                            str(nk): str(nv) for nk, nv in v.items() if nk and isinstance(nv, str) and nv.strip()
                        }
                    else:
                        self.settings[k] = v
            if not self.settings.get("screenshot_folder"):
                self.settings["screenshot_folder"] = str(default_desktop_dir())
            try:
                if any(key in (patch or {}) for key in telemetry.FLAGS):
                    telemetry.patch_consent(self.settings, patch)
                self._write_settings_locked()
            except Exception:
                self.settings = previous
                raise
            if any(key in (patch or {}) for key in telemetry.FLAGS):
                self.upload.configure(previous)
            self._sync_logging()
            if "error_reports" in (patch or {}):
                self.errors.kick()
            self.fast_expand_mgr.configure(self.settings)
            self.twitch_bot.configure(self.settings)
            if "auto_backfill_kills" in (patch or {}):
                self.backfill.set_enabled(bool(self.settings.get("auto_backfill_kills", True)))

            identity_changed = any(self.settings.get(k) != previous.get(k) for k in ("main_names", "own_handles", "not_own_handles"))
            if identity_changed:
                self.upload.snapshots.pop("device", None)
            if account_changed and self.monitor.started and not os.environ.get("CXL_WV2_WATCH_DIR", "").strip():
                from sco_brutal_plus import replay_library
                new_acc = replay_library.account_folder(self.data_dir, self.settings.get("account_folder"))
                self.monitor.set_watch_dir(str(new_acc))
            elif identity_changed and self.analysis is not None:
                self._refresh_ally_index(refresh_accounts=True)
            if identity_changed and self._live_slots:
                self.build_live_ally_winrates(self._live_slots)
            return telemetry.public_settings(self.settings)

    def reset_settings(self) -> dict:
        with self.lock:
            had_names = bool(self.settings.get("main_names"))
            preserved_notes = dict(self.settings.get("player_notes") or {})
            preserved_acc = self.settings.get("account_folder")
            cfg = dict(DEFAULT_SETTINGS)
            cfg["charts"] = dict(DEFAULT_SETTINGS["charts"])
            cfg["twitchbot"] = dict(DEFAULT_TWITCHBOT_CONFIG)
            cfg["screenshot_folder"] = str(default_desktop_dir())
            cfg["player_notes"] = preserved_notes
            cfg["own_handles"] = list(self.settings.get("own_handles") or [])
            cfg["not_own_handles"] = list(self.settings.get("not_own_handles") or [])
            cfg["account_folder"] = preserved_acc
            for key in ("language", "language_chosen", "quick_start_shown"):
                cfg[key] = self.settings.get(key, DEFAULT_SETTINGS[key])
            cfg.update({k: self.settings[k] for k in telemetry.DEFAULTS if k in self.settings})
            cfg.update({k: self.settings[k] for k in update_check.DEFAULTS if k in self.settings})
            cfg.update({k: self.settings[k] for k in feedback.DEFAULTS if k in self.settings})
            cfg.update({k: self.settings[k] for k in error_reports.DEFAULTS if k in self.settings})
            previous = self.settings
            self.settings = cfg
            try:
                self._write_settings_locked()
            except Exception:
                self.settings = previous
                raise
            self._sync_logging()
            self.fast_expand_mgr.configure(self.settings)
            self.twitch_bot.configure(self.settings)
            self.backfill.set_enabled(bool(self.settings.get("auto_backfill_kills", True)))
            if had_names and self.analysis is not None:
                self._refresh_ally_index(refresh_accounts=True)
            return telemetry.public_settings(self.settings)

    def _ensure_loaded(self):
        with self.lock:
            if self.analysis is not None:
                return
            from SCOFunctions import MassReplayAnalysis as mra
            from sco_brutal_plus import replay_library
            from sco_brutal_plus.database import ReplayDatabase, atomic_write
            from sco_brutal_plus.replay_factor_index import ReplayFactorIndex
            from sco_brutal_plus.replay_factors import RETRY_NAMES

            cache_path = self.data_dir / "cache_overall_stats"
            factor_cache_path = self.data_dir / "cache_replay_factor_evidence.json"
            self.factor_index = ReplayFactorIndex(factor_cache_path, set(RETRY_NAMES) - {"Random"},
                                                  log=self._append_log)

            analysis = mra.mass_replay_analysis.__new__(mra.mass_replay_analysis)
            analysis.cachefile = str(cache_path)
            analysis.ReplayData = []
            analysis.ReplayDataAll = []
            analysis.parsed_replays = set()
            analysis.main_handles = set()
            analysis.main_names = set()
            analysis.current_replays = set()
            analysis.winrate_data = {}
            analysis.name_handle_dict = {}
            analysis.closing = False
            analysis.full_analysis_finished = False

            store = ReplayDatabase(analysis, self.data_dir, mra, factor_index=self.factor_index)
            backup_ally_cache(self.data_dir)
            good_copy = cache_path.with_name(cache_path.name + ".bak")
            current, recovered = store.read_or_recover(
                cache_path, (good_copy, store.history_path), self._append_log)
            history, _ = store.read_or_recover(store.history_path, log=self._append_log)
            if current:
                try:
                    atomic_write(cache_path if recovered else good_copy, current)
                except OSError as exc:
                    self._append_log(f"Cache copy not written: {type(exc).__name__}")
            store.remember(history)
            store.remember(current)
            analysis._current_database = store

            account = replay_library.account_folder(self.data_dir, self.settings.get("account_folder"))
            self.analysis = analysis
            self.store = store
            self._project_folder(str(account), current)
            self.monitor.start(str(account))
            if self.settings.get("full_analysis_atstart"):
                self.control_full_analysis("start")
            self.backfill.start_initial()
            self._start_factor_refresh()
            self.upload.configure()

    def _start_factor_refresh(self):
        threading.Thread(target=self._refresh_factors, args=(self.backfill.generation,),
                         name="factor-refresh", daemon=True).start()

    def _refresh_factors(self, generation):
        """Read Brutal+ factors again for local games without current evidence, newest first.

        That is a game an earlier version could not reconstruct, or one from an older cache.
        """
        from sco_brutal_plus.database import normalized
        index, coordinator = self.factor_index, self.backfill
        if index is None:
            return
        stale = lambda: coordinator.stop_flag or generation != coordinator.generation
        with self.lock:
            pending = [r for r in self.analysis.ReplayData if index.eligible(r)
                       and index.lookup(r.file, r.hash) is None and os.path.isfile(r.file)]
        pending.sort(key=lambda r: str(r.date or ""), reverse=True)
        changed = False
        for record in pending:
            while self.monitor.is_in_match() and not stale():
                time.sleep(1.0)
            if stale():
                break
            evidence = index.read(record)  # Decodes outside the lock.
            if not evidence or not evidence["mutators"]:
                continue
            with self.lock:
                if stale():
                    break
                for rows in (self.analysis.ReplayDataAll, self.analysis.ReplayData):
                    for i, row in enumerate(rows):
                        if row.hash == record.hash and normalized(row.file) == normalized(record.file):
                            rows[i] = index.project(row, evidence)
                            self.store.remember([rows[i]])
                self.analysis._match_stamp = None
                changed = True
                shown = self._record_for_hash(record.hash)
                if shown is not None:
                    row = self._serialize_game_row(shown)
                    send_json({"event": "game_updated", "hash": row["hash"], "prev_hash": record.hash, "replay": row})
        index.save()
        if changed:
            with self.lock:
                if not stale():
                    self._refresh_ally_index()
                    try:
                        self.analysis.save_cache()
                    except Exception as exc:
                        self._append_log(f"Factor refresh save error: {type(exc).__name__}")

    def _project_folder(self, folder, records):
        """Share the startup projection with runtime changes. Keep other folders on disk."""
        from sco_brutal_plus.database import cooperative, normalized
        a, store = self.analysis, self.store
        store.root = folder
        store.files = {}
        store.hash_cache.clear()
        store.skip_hashes.clear()
        store.rejected_files.clear()
        store.load_manifest()
        prefix = normalized(folder).rstrip(os.sep) + os.sep if folder else ""
        active, inactive = [], []
        for r in records:
            if not (r.hash and cooperative(r) and r.version == store.module.REPLAY_DATA_VERSION):
                continue
            (active if prefix and normalized(r.file).startswith(prefix) else inactive).append(r)
        if self.factor_index is not None:
            self.factor_index.apply_cached(active)
        store.remember(active)
        a._inactive_replays = inactive
        a.ReplayData = active
        a.ReplayDataAll = list(active)
        a.parsed_replays = {r.hash for r in active}
        a.current_replays = {r.file for r in active}
        a.full_analysis_finished = bool(active) and all(r.full_analysis for r in active)
        a._match_stamp = None
        a._match_by_hash = {}
        a._match_rows = []
        self._refresh_ally_index(refresh_accounts=True)

    def _compute_counts(self, serialized_rows: list | None = None, *, records=None) -> dict:
        from SCOFunctions.SC2Dictionaries import weekly_mutations
        from sco_brutal_plus import replay_library

        if serialized_rows is None:
            rows = records if records is not None else replay_library.games_rows(self.analysis)
            # Avoid loading factor details and checking every media path on each new row.
            serialized_rows = [{
                "archived": replay_library.is_archived(self.analysis, r),
                "map_name": r.map_name, "result": r.result,
                "p1": r.players[1], "p2": r.players[2],
                "weekly_title": self.weekly_signatures.get((r.map_name, frozenset(r.mutators)), "")
                                if r.weekly and r.mutators else "",
            } for r in rows]

        local_rows = [r for r in serialized_rows if not r["archived"]]
        maps_set = {r["map_name"] for r in local_rows if r["map_name"]}
        players_set = set()
        for r in local_rows:
            for p in (r["p1"], r["p2"]):
                if p.get("name"):
                    players_set.add(p["name"])
        weeklies_done = {
            r["weekly_title"]
            for r in local_rows
            if r["weekly_title"] and r["result"] == "Victory"
        }
        return {
            "games_local": len(local_rows),
            "games_total": len(serialized_rows),
            "maps": len(maps_set),
            "weeklies_done": len(weeklies_done),
            "weeklies_total": len(weekly_mutations),
            "players": len(players_set),
        }

    def _factor_details(self, record, local_file: str | None) -> dict:
        level = getattr(record, "brutal_plus", 0) or 0
        mutators = list(getattr(record, "mutators", None) or [])
        source = "replay_mutators" if mutators else "none"
        status = ""
        note = ""
        complete = True

        if level and not record.weekly and not getattr(record, "extension", 0):
            ev = None
            if local_file and self.factor_index is not None:
                ev = self.factor_index.lookup(local_file, expected_hash=record.hash)
            if ev:
                mutators = list(ev.get("mutators") or mutators)
                source = ev.get("source") or "unknown"
                complete = bool(ev.get("complete"))
                if source == "seed_reconstruction":
                    tier = ev.get("seed_tier")
                    warnings = ev.get("warnings") or ()
                    if "seed_tracker_conflict" in warnings:
                        status = "待核对"
                        note = "录像事件与复算名单冲突，待核对。"
                    else:
                        status = "种子复算"
                        if tier == "validated":
                            note = "根据录像随机种子复算。此版本/地图组合已用参考录像核验。"
                        else:
                            note = "根据录像随机种子复算。此版本/地图组合尚无游戏内标准答案。"
                elif source == "retry_indexes":
                    status = "录像编号"
                    note = "来源：录像写入的重试因子编号。"
                elif source == "score_summary":
                    status = "结算记录"
                    note = "来源：同局双方结算的四个因子编号槽。"
                elif source == "pool_limit":
                    status = "已核全"
                    note = "已核对本局地图和模组版本。已识别因子达到该难度的因子数量或点数上限。"
                elif source == "screenshot":
                    status = "实战截图" if complete else "部分识别"
                    note = "已从本局实战截图中核对可见图标。"
                elif mutators:
                    status = "部分识别"
                    note = "录像中有这些因子专属的单位或科技升级事件，其余因子未知。"
                else:
                    status = "未录"
                    complete = False
            elif mutators:
                status = "历史记录"
                source = "saved_history"
            else:
                status = "未录"
                source = "unknown"
                complete = False

        return {
            "mutators": mutators,
            "factor_source": source,
            "factor_status": status,
            "factor_note": note,
            "factors_complete": complete,
        }

    def _enrich_overlay_event(self, event: dict, file_path: str | None, record=None) -> dict:
        from sco_brutal_plus.replay_factors import read_replay_factors

        # Weekly title enrichment
        muts = list(event.get("mutators") or [])
        if event.get("weekly") and muts:
            en_title = self.weekly_signatures.get((event.get("map_name"), frozenset(muts)), "")
            if en_title:
                event["scoWeeklyTitle"] = {
                    "en": en_title,
                    "zh": self.weekly_titles_zh.get(en_title, en_title),
                }

        # Brutal+ factor enrichment via cache or live seed_factors.py
        if (event.get("B+") or 0) > 0 and not event.get("weekly") and not (event.get("extension") or 0):
            factors = self._factor_details(record, file_path) if record is not None else {
                "mutators": muts,
                "factor_source": "none",
                "factor_status": "",
                "factor_note": "",
                "factors_complete": False,
            }
            if not factors["mutators"] and file_path and os.path.isfile(file_path):
                try:
                    live_res = read_replay_factors(file_path)
                    if live_res.get("mutators"):
                        factors["mutators"] = list(live_res["mutators"])
                        factors["factor_source"] = live_res.get("source", "unknown")
                        factors["factors_complete"] = bool(live_res.get("complete"))
                        if factors["factor_source"] == "seed_reconstruction":
                            factors["factor_status"] = "种子复算"
                            factors["factor_note"] = "根据录像随机种子复算。"
                        elif factors["factor_source"] == "retry_indexes":
                            factors["factor_status"] = "录像编号"
                            factors["factor_note"] = "来源：录像写入的重试因子编号。"
                except Exception:
                    pass
            if factors["mutators"]:
                event["mutators"] = factors["mutators"]
            event["scoFactorSource"] = factors["factor_source"]
            event["scoFactorStatus"] = factors["factor_status"]
            event["scoFactorNote"] = factors["factor_note"]
            event["scoFactorsComplete"] = factors["factors_complete"]
        return event

    def _serialize_game_row(self, record) -> dict:
        from SCOFunctions.MassReplayAnalysis import get_masterises
        from SCOFunctions.SC2Dictionaries import CommanderMastery
        from sco_brutal_plus import difficulty, match_groups, replay_library

        analysis = self.analysis
        group = replay_library.match_info(analysis, record)
        archived = replay_library.is_archived(analysis, record)
        verified_copy = replay_library.is_verified_copy(analysis, record)
        media = group.media if group else ()
        local_file = media[0].file if media else (None if archived else record.file)

        slots = replay_library.ordered_ids(record, analysis.main_handles)
        p1_raw, p2_raw = record.players[slots[0]], record.players[slots[1]]

        def pack_player(p, slot):
            cmd = p.get("commander") or ""
            m_vals = p.get("masteries") or ()
            if len(m_vals) == 6:
                try:
                    m_vals = list(get_masterises(record, slot))
                except Exception:
                    m_vals = list(m_vals)
            else:
                m_vals = list(m_vals)
            m_names = list(CommanderMastery.get(cmd, ()))
            return {
                "name": p.get("name") or "",
                "handle": p.get("handle") or "",
                "commander": cmd,
                "commander_level": p.get("commander_level"),
                "prestige_name": p.get("prestige_name") or "",
                "kills": p.get("kills"),
                "apm": p.get("apm"),
                "masteries": m_vals,
                "mastery_names": m_names,
            }

        factors = self._factor_details(record, local_file)
        mutators = factors["mutators"]
        weekly_title = ""
        if record.weekly and mutators:
            weekly_title = self.weekly_signatures.get((record.map_name, frozenset(mutators)), "")

        proofs = replay_library.evidence(analysis).records
        game_ver = ""
        for m in media:
            game_ver = match_groups.saved_game_version(proofs.get(m.hash))
            if game_ver:
                break
        if not game_ver:
            game_ver = match_groups.saved_game_version(proofs.get(record.hash))

        plus_lvl = difficulty.plus_level(record)
        alength = getattr(record, "accurate_length", None)
        form_len = getattr(record, "form_alength", "") or ""
        if alength is not None and 0 < alength < 1:
            form_len = "<1 s"

        messages = getattr(record, "messages", None) or []

        return {
            "hash": record.hash,
            "ally_info_reason": self._replay_partner(record.hash)[1],
            "file": local_file or record.file,
            "date": record.date,
            "map_name": record.map_name,
            "result": record.result,
            "length": getattr(record, "length", None),
            "accurate_length": alength,
            "form_alength": form_len,
            "region": getattr(record, "region", "") or "",
            "brutal_plus": record.brutal_plus,
            "plus_level": plus_lvl,
            "ext_difficulty": record.ext_difficulty or "",
            "difficulty": list(record.difficulty or ()),
            "weekly": bool(record.weekly),
            "extension": getattr(record, "extension", 0) or 0,
            "weekly_title": weekly_title,
            "comp": getattr(record, "comp", "") or "",
            "enemy_race": getattr(record, "enemy_race", "") or "",
            "archived": archived,
            "verified_copy": verified_copy,
            "has_local_file": bool(local_file and os.path.isfile(local_file)),
            "full_analysis": bool(record.full_analysis),
            "media_count": len(media),
            "media_paths": [m.file for m in media],
            "game_version": game_ver,
            "message_count": len(messages),
            "p1": pack_player(p1_raw, slots[0]),
            "p2": pack_player(p2_raw, slots[1]),
            **factors,
        }

    def _claim_new_replay(self, digest):
        with self.lock:
            if not digest or digest in self.analysis.parsed_replays or digest in self._incoming_hashes:
                return False
            self._incoming_hashes.add(digest)
            return True

    def _release_new_replay(self, digest):
        with self.lock:
            self._incoming_hashes.discard(digest)

    def _commit_offline_replay(self, formatted):
        """Update only per-record state. Projection, counts and UI publication are batched."""
        from sco_brutal_plus.database import cooperative
        if not cooperative(formatted):
            return False
        if formatted.brutal_plus and not formatted.weekly and not formatted.extension:
            try:
                evidence = self.factor_index.read(formatted)
                formatted = self.factor_index.project(formatted, evidence) or formatted
                self.factor_index.save()
            except Exception:
                self._append_log("Offline import: factor evidence unavailable")
        return self._add_current_record(formatted)

    def _add_current_record(self, formatted):
        from sco_brutal_plus import replay_library
        from sco_brutal_plus.database import normalized
        a = self.analysis
        try:
            replay_library.identify_new_record(a, formatted)
        except Exception as exc:
            self._append_log(f"Replay identity unavailable: {type(exc).__name__}")
        self.store.remember([formatted])
        self.store.files[normalized(formatted.file)] = (formatted.file, formatted.hash)
        a.ReplayDataAll.append(formatted)
        a.ReplayData.append(formatted)
        a.current_replays.add(formatted.file)
        a.parsed_replays.add(formatted.hash)
        a.full_analysis_finished = formatted.full_analysis and (
            len(a.ReplayDataAll) == 1 or a.full_analysis_finished)
        a._match_stamp = None
        return True

    def _rebind_missing_file(self, path, digest):
        """Reuse a moved replay only after verifying its digest and losing the original."""
        from sco_brutal_plus.database import normalized
        from sco_brutal_plus.replay_files import file_status
        a = self.analysis
        active = digest in a.parsed_replays
        source = a.ReplayDataAll if active else getattr(a, "_inactive_replays", ())
        old = next((r for r in source if r.hash == digest), None)
        if (not old or normalized(old.file) == normalized(path) or file_status(old.file) != "missing"
                or file_status(path) != "local"):
            return False
        moved = old._replace(file=path)
        if active:
            for records in (a.ReplayDataAll, a.ReplayData):
                for i, record in enumerate(records):
                    if record.hash == digest:
                        records[i] = moved
                        break
            a.current_replays.discard(old.file)
            a.current_replays.add(path)
            self.store.files.pop(normalized(old.file), None)
            self.store.files[normalized(path)] = (path, digest)
            self.store.remember([moved])
            a._match_stamp = None
        else:
            source.remove(old)
            self._add_current_record(moved)
        self.backfill.pending_imports.append(moved)
        self.backfill._unsaved_changes += 1
        if self._needs_backfill(moved):
            with self.backfill.cond:
                self.backfill.attempted_hashes.discard(digest)
                self.backfill._populate_bg_queue_locked()
                self.backfill.cond.notify_all()
        return True

    def _publish_offline_batch(self, records):
        from sco_brutal_plus import replay_library
        a = self.analysis
        added = {r.hash for r in records}
        prior = {r.hash for r in getattr(a, "_match_rows", ())} - added
        rows = replay_library.games_rows(a)
        counts = self._compute_counts(records=rows)
        positions = {h: i for i, h in enumerate(
            r.hash for r in rows if not replay_library.is_archived(a, r))}
        groups = {g.record.hash: g for g in (replay_library.match_info(a, r) for r in records)}
        for digest in sorted(groups, key=lambda h: positions.get(h, len(positions))):
            group = groups[digest]
            row = self._serialize_game_row(group.record)
            send_json({
                "event": "game_updated", "startup_import": True, "hash": digest,
                "prev_hash": next((h for h in group.hashes if h in prior), None),
                "replay": row, "counts": counts,
                "local_index": positions.get(digest, len(positions)),
            })

    def ingest_new_replay(self, file_path: str) -> dict | bool:
        """An event or True means handled. False leaves transient failures retryable."""
        self._ensure_loaded()
        from SCOFunctions.HelperFunctions import get_hash
        generation = self.backfill.generation
        digest = get_hash(file_path)
        if not digest:
            return False
        with self.lock:
            if generation != self.backfill.generation:
                return False
            if "[MM]" not in file_path and self._rebind_missing_file(file_path, digest):
                self.backfill._flush_cache()
                return True
            if digest in self.analysis.parsed_replays:
                return True
            if not self._claim_new_replay(digest):
                return False
        try:
            return self._ingest_live_replay(file_path, digest, generation)
        finally:
            self._release_new_replay(digest)

    def _ingest_live_replay(self, file_path: str, rhash: str, generation=None) -> dict | bool:
        from SCOFunctions.ReplayAnalysis import parse_and_analyse_replay
        from sco_brutal_plus import replay_library
        from sco_brutal_plus.database import cooperative

        with self.lock:
            handles = set(self.analysis.main_handles)
            if generation is None:
                generation = self.backfill.generation

        parsed = parse_and_analyse_replay(file_path, handles)
        if not isinstance(parsed, dict) or len(parsed) <= 1:
            return False
        if not (parsed.get("mainCommander") or parsed.get("allyCommander")):
            return True

        # Live summaries need only one recognised commander. The library and
        # session counters require a valid official two-commander recording.
        parser = parsed.get("parser")
        formatted = None
        if ("[MM]" not in file_path and isinstance(parser, dict) and parser.get("isBlizzard", True)
                and parsed.get("mainCommander") and parsed.get("allyCommander")):
            parser.update(hash=rhash, file=file_path)
            candidate = self.analysis.format_data(parsed)
            if candidate is not None and self.analysis.replay_entry_valid(candidate) and cooperative(candidate):
                formatted = candidate

        # Decode Brutal+ factors (seed_factors.py) outside self.lock without scanning Battle.net summary dirs
        if formatted is not None and formatted.brutal_plus and not formatted.weekly and not getattr(formatted, "extension", 0):
            try:
                ev = self.factor_index.read(formatted)
                updated_rec = self.factor_index.project(formatted, ev)
                self.factor_index.save()
                if updated_rec is not None and updated_rec is not formatted:
                    formatted = updated_rec
            except Exception:
                pass

        with self.lock:
            if generation != self.backfill.generation:
                return False
            if formatted is None:
                row = prev_hash = None
                counts = self._compute_counts()
                is_fastest = False
            else:
                a = self.analysis
                prior = {r.hash for r in replay_library.games_rows(a)}
                try:
                    is_fastest = bool(a.check_for_record(parsed))
                except Exception:
                    is_fastest = False
                self._add_current_record(formatted)
                rows = replay_library.games_rows(a)
                group = replay_library.match_info(a, formatted)
                prev_hash = next((h for h in group.hashes if h in prior), None)
                self._refresh_ally_index(refresh_accounts=True)
                try:
                    a.save_cache()
                except Exception as exc:
                    self._append_log(f"Live replay cache save failed: {type(exc).__name__}")
                row = self._serialize_game_row(group.record)
                counts = self._compute_counts(records=rows)
                if prev_hash:
                    # Second local recording of an existing match: replace, never replay its result.
                    local = [r.hash for r in rows if not replay_library.is_archived(a, r)]
                    return {
                        "event": "game_updated", "startup_import": True, "hash": row["hash"],
                        "prev_hash": prev_hash, "replay": row, "counts": counts,
                        "local_index": next((i for i, h in enumerate(local) if h == row["hash"]), len(local)),
                    }
                result_str = parsed.get("result")
                if result_str in self.session_games:
                    self.session_games[result_str] += 1

            # Build clean JSON-serializable overlay event (strip giant raw parser dict)
            overlay_event = {k: v for k, v in parsed.items() if k != "parser"}
            overlay_event["replaydata"] = True
            overlay_event["newReplay"] = True
            overlay_event["file"] = file_path
            overlay_event["hash"] = row["hash"] if row else rhash
            overlay_event["fastest"] = is_fastest
            if self.settings.get("show_session", True):
                overlay_event["Victory"] = self.session_games["Victory"]
                overlay_event["Defeat"] = self.session_games["Defeat"]
            self._enrich_overlay_event(overlay_event, file_path, formatted)
            self.twitch_bot.update_last_replay(overlay_event)

            # Hidden legacy feature: optional web upload when aom_account + aom_secret_key are configured in Settings.json
            if (self.settings.get("aom_account") or "").strip() and (self.settings.get("aom_secret_key") or "").strip():
                cfg_snap = dict(self.settings)
                parsed_snap = dict(parsed)

                def _bg_upload():
                    res = upload_to_aom(file_path, parsed_snap, cfg_snap, log_fn=self._append_log)
                    if res.get("attempted"):
                        send_json({"event": "upload_status", "response": res.get("response", "Error")})

                threading.Thread(target=_bg_upload, name="aom-replay-upload", daemon=True).start()

            return {
                "event": "new_replay", "prev_hash": prev_hash,
                "replay": row,
                "overlay_event": overlay_event,
                "counts": counts,
                "auto_hide_seconds": int(self.settings.get("duration", 60) or 0),
                "force_hide": bool(self.settings.get("force_hide_overlay", False)),
                "session_games": dict(self.session_games),
            }

    def _refresh_ally_index(self, refresh_accounts=False):
        from ally_summary import AllyIndex
        a = self.analysis
        if refresh_accounts:
            marked = set(self.settings.get("own_handles") or ())
            # Accounts the user said are not theirs, although this PC has a folder for them.
            excluded = set(self.settings.get("not_own_handles") or ()) - marked
            if excluded:
                a.refresh_local_accounts(self.store.root, marked, excluded)
            elif marked:
                a.refresh_local_accounts(self.store.root, marked)
            else:
                a.refresh_local_accounts(self.store.root)
            # A custom folder may have neither account directories nor owner paths.
            # Use only explicitly configured names, never infer owners by frequency.
            if not a.main_handles and not a.main_names:
                names = self.settings.get("main_names")
                if isinstance(names, str):
                    names = [names]
                if isinstance(names, list):
                    a.main_names = {n.strip() for n in names if isinstance(n, str) and n.strip()}
        self.ally_index = AllyIndex(a.ReplayDataAll, a.main_names, a.main_handles)
        if getattr(self, "_self_comparison_requested", False):
            send_json({"event": "ally_index_updated"})
        if hasattr(self, "upload"):
            self.upload.changed()

    def _no_ally_summary(self, reason):
        with self.lock:
            if reason != self.last_ally_reason and reason in {"unknown_account", "both_local", "not_coop"}:
                self._append_log(f"[ally] skipped reason={reason}")
            self.last_ally_reason = reason
            self.last_ally_playerdata = None
            if reason == "not_started":
                self._live_slots = None

    def _ally_summary(self, name, handle=None):
        notes = self.settings.get("player_notes") or {}
        return self.ally_index.summary(name, notes.get(name, ""), handle)

    def _replay_partner(self, digest):
        if self.ally_index is None:
            return None, "unavailable", ""
        current = self.ally_index.replay_partner(digest)
        if current is not None:
            return current
        # The home page has already grouped the cached rows. Never rebuild on click.
        group = getattr(self.analysis, "_match_by_hash", {}).get(digest)
        if not group or group.record.hash != digest or digest in self.analysis.parsed_replays:
            return None, "unavailable", ""
        return self.ally_index.archived_partner(group.record)

    def get_replay_ally_summary(self, replay_hash: str) -> dict:
        # Do not start the monitor, schedule work or overwrite the live hotkey payload.
        with self.lock:
            name, reason, excluded = self._replay_partner(replay_hash)
            if reason:
                return {"data": None, "reason": reason}
            handle = self.ally_index.replay_handle(replay_hash)
            if not handle and excluded == "archived":
                handle = self.ally_index.archived_handle(self.analysis._match_by_hash[replay_hash].record)
            data = self._ally_summary(name, handle)
            if excluded:
                data["excluded"] = excluded
            return {"data": data, "reason": "ok"}

    def get_player_ally_summary(self, name, handle=None) -> dict:
        # The home page's ally card for a row of the Players page. Read-only like the above.
        with self.lock:
            if self.ally_index is None or not isinstance(name, str) or not name.strip():
                return {"data": None, "reason": "unavailable"}
            data = self._ally_summary(name, handle if isinstance(handle, str) and handle else None)
            # Own accounts and players met only in games the card leaves out have no history to show.
            if not data.get("n"):
                return {"data": None, "reason": "unavailable"}
            return {"data": data, "reason": "ok"}

    def build_live_ally_winrates(self, sc2_players: list) -> dict | None:
        from ally_summary import live_partner
        self._ensure_loaded()
        with self.lock:
            self._live_slots = [{k: p.get(k) for k in ("id", "type", "name")}
                                for p in sc2_players if p.get("id") in (1, 2)]
            name, reason = live_partner(self._live_slots, self.analysis.main_names)
            if not name:
                self._no_ally_summary(reason)
                return None
            self.last_ally_playerdata = self._ally_summary(name)
            self.last_ally_reason = "ok"
            return self.last_ally_playerdata

    def get_games(self) -> dict:
        t0 = time.perf_counter()
        self._ensure_loaded()
        from sco_brutal_plus import replay_library

        with self.lock:
            rows = replay_library.games_rows(self.analysis)
            serialized = [self._serialize_game_row(r) for r in rows]
            counts = self._compute_counts(serialized)

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "games": serialized,
            "counts": counts,
            "data_dir": str(self.data_dir),
            "account_folder": self.store.root if self.store else "",
            "import_info": self.import_info,
            "monitor": self.monitor.status(),
            "backfill": self.backfill.status() if self.backfill else None,
            "load_ms": elapsed_ms,
        }

    def _record_for_hash(self, digest):
        """Every media hash in a match resolves to the same representative."""
        from sco_brutal_plus import replay_library
        replay_library.groups(self.analysis)
        group = self.analysis._match_by_hash.get(digest)
        return group.record if group else None

    def get_game_chat(self, replay_hash: str) -> dict:
        self._ensure_loaded()
        from sco_brutal_plus import replay_library

        with self.lock:
            record = self._record_for_hash(replay_hash)
            if record is None:
                return {"hash": replay_hash, "messages": []}
            slots = replay_library.ordered_ids(record, self.analysis.main_handles)
            main_slot = slots[0]
            msgs = []
            for m in getattr(record, "messages", None) or []:
                slot = m.get("player", 1)
                pname = ""
                if isinstance(slot, int) and 0 <= slot < len(record.players):
                    pname = record.players[slot].get("name") or ""
                msgs.append({
                    "time": m.get("time", 0),
                    "player_slot": 1 if slot == main_slot else 2,
                    "player_name": pname,
                    "text": m.get("text", ""),
                })
            return {"hash": replay_hash, "map_name": record.map_name, "messages": msgs}

    def _record_missing_kills(self, record) -> bool:
        if record is None:
            return False
        if not getattr(record, "full_analysis", False):
            return True
        pls = getattr(record, "players", None) or ()
        if len(pls) >= 3:
            k1 = pls[1].get("kills")
            k2 = pls[2].get("kills")
            if k1 is None or k2 is None:
                return True
        return False

    def _needs_backfill(self, record) -> bool:
        from SCOFunctions.performance_metrics import PERFORMANCE_VERSION
        return self._record_missing_kills(record) or any(
            (record.players[i].get("performance") or {}).get("version") != PERFORMANCE_VERSION
            for i in (1, 2)
        )

    def _list_backfill_candidates(self) -> list[str]:
        if self.analysis is None:
            return []
        with self.lock:
            from sco_brutal_plus import replay_library
            from sco_brutal_plus.database import normalized
            root = self.backfill.selected_root
            rows = replay_library.games_rows(self.analysis)
            cands = []
            for r in rows:
                if replay_library.is_archived(self.analysis, r):
                    continue
                if not self._needs_backfill(r):
                    continue
                grp = replay_library.match_info(self.analysis, r)
                med = grp.media if grp else ()
                lf = med[0].file if med else r.file
                # An account change supersedes the entire previous automatic queue.
                if root is not None and (not root or not lf or not normalized(lf).startswith(root)):
                    continue
                if lf and os.path.isfile(lf):
                    cands.append((str(r.date or ""), r.hash))
            # Newest first!
            cands.sort(key=lambda x: x[0], reverse=True)
            return [h for _, h in cands]

    def _resolve_backfill_target(self, replay_hash: str):
        if self.analysis is None:
            return None
        with self.lock:
            from sco_brutal_plus import replay_library
            rows = replay_library.games_rows(self.analysis)
            rec = next((r for r in rows if r.hash == replay_hash), None)
            if rec is None:
                rec = next((r for r in self.analysis.ReplayDataAll if r.hash == replay_hash), None)
            if rec is None or not self._needs_backfill(rec):
                return None
            grp = replay_library.match_info(self.analysis, rec)
            med = grp.media if grp else ()
            lf = med[0].file if med else rec.file
            if not lf or not os.path.isfile(lf):
                return None
            return (lf, set(self.analysis.main_handles), rec)

    def _merge_performance(self, record, formatted):
        """Avoid rebuilding match groups or notifying the games list for metrics alone."""
        if record.hash != formatted.hash or self._needs_backfill(formatted):
            return False
        with self.lock:
            for i in (1, 2):
                record.players[i]["performance"] = formatted.players[i]["performance"]
            if hasattr(self, "upload"):
                self.upload.changed()
            return True

    def _commit_formatted_record(self, formatted, expected_hash: str | None = None) -> dict | None:
        if formatted is None or self.analysis is None:
            return None
        from sco_brutal_plus.database import normalized
        with self.lock:
            # Preserve any cached Brutal+ seed/evidence mutators on the updated record
            if self.factor_index is not None:
                try:
                    tmp = [formatted]
                    self.factor_index.apply_cached(tmp)
                    formatted = tmp[0]
                except Exception:
                    pass

            # Always keep formatted.hash as the true file MD5; match in ReplayDataAll/ReplayData
            # by true hash or normalized local path (handles dual-box match groups cleanly).
            norm_fp = normalized(formatted.file) if getattr(formatted, "file", None) else ""
            target_hashes = {formatted.hash}
            if expected_hash:
                target_hashes.add(expected_hash)

            replaced = False
            for idx, r in enumerate(self.analysis.ReplayDataAll):
                if r.hash == formatted.hash or (norm_fp and normalized(r.file) == norm_fp):
                    self.analysis.ReplayDataAll[idx] = formatted
                    replaced = True
                    break
            if not replaced:
                for idx, r in enumerate(self.analysis.ReplayDataAll):
                    if r.hash in target_hashes:
                        self.analysis.ReplayDataAll[idx] = formatted
                        replaced = True
                        break
            if not replaced:
                self.analysis.ReplayDataAll.append(formatted)

            replaced_active = False
            for idx, r in enumerate(self.analysis.ReplayData):
                if r.hash == formatted.hash or (norm_fp and normalized(r.file) == norm_fp):
                    self.analysis.ReplayData[idx] = formatted
                    replaced_active = True
                    break
            if not replaced_active and replaced:
                self.analysis.ReplayData.append(formatted)

            if self.store is not None:
                self.store.remember([formatted])
            # Force replay_library.groups() to re-rank match groups with the newly full-analyzed record
            self.analysis._match_stamp = None
            self.analysis.full_analysis_finished = bool(self.analysis.ReplayDataAll) and all(
                r.full_analysis for r in self.analysis.ReplayDataAll
            )
            self._refresh_ally_index()
            return self._serialize_game_row(self._record_for_hash(formatted.hash) or formatted)

    def _parse_overlay_file(self, file_path, handles):
        from SCOFunctions.ReplayAnalysis import parse_and_analyse_replay
        try:
            parsed = parse_and_analyse_replay(file_path, handles)
            if not isinstance(parsed, dict) or len(parsed) <= 1:
                raise ValueError("empty replay")
            return parsed
        except Exception as exc:
            self._append_log(f"Overlay replay analysis failed: {type(exc).__name__}")
            if self.settings.get("language") != "zh":
                raise ValueError("Cannot analyse this replay. Check that the file is complete and readable.") from None
            raise ValueError("无法解析此录像，请检查文件是否完整且可读。") from None

    def get_overlay_event(self, replay_hash: str) -> dict:
        self._ensure_loaded()
        from sco_brutal_plus import replay_library

        with self.lock:
            generation = self.backfill.generation
            record = self._record_for_hash(replay_hash)
            if record is None:
                raise ValueError(f"Replay hash not found: {replay_hash}")

            group = replay_library.match_info(self.analysis, record)
            media = group.media if group else ()
            local_file = media[0].file if media else (None if replay_library.is_archived(self.analysis, record) else record.file)
            was_incomplete = not replay_library.is_archived(self.analysis, record) and self._record_missing_kills(record)

            event = replay_library.cached_event(self.analysis, record)
            handles = set(self.analysis.main_handles)

        if event is None and local_file and os.path.isfile(local_file):
            parsed = self._parse_overlay_file(local_file, handles)
            if parsed.get("replaydata"):
                event = {k: v for k, v in parsed.items() if k != "parser"}
                event["hash"] = record.hash
                event["file"] = local_file
                if was_incomplete and parsed.get("parser"):
                    try:
                        with self.lock:
                            if generation == self.backfill.generation:
                                formatted = self.analysis.format_data(parsed)
                                if formatted is not None and self.analysis.replay_entry_valid(formatted):
                                    updated_row = self._commit_formatted_record(formatted, expected_hash=record.hash)
                                    if updated_row is not None:
                                        event["hash"] = updated_row["hash"]
                                        send_json({"event": "game_updated", "hash": updated_row["hash"], "prev_hash": record.hash, "replay": updated_row})
                                        self.analysis.save_cache()
                    except Exception:
                        pass
        if event is None:
            event = replay_library.summary_event(self.analysis, record)
        if event is None:
            raise ValueError("Unable to build overlay event for selected replay")

        return self._enrich_overlay_event(event, local_file, record)

    def get_overlay_event_by_file(self, file_path: str) -> dict:
        """Resolve overlay event from a physical file path (for Weeklies/Statistics fastest run/Manual parse)."""
        self._ensure_loaded()
        from SCOFunctions.HelperFunctions import get_hash
        from sco_brutal_plus.database import normalized

        norm = normalized(file_path)
        with self.lock:
            digest = next((r.hash for r in self.analysis.ReplayDataAll if normalized(r.file) == norm), None)
            handles = set(self.analysis.main_handles)
        rhash = digest or get_hash(file_path)
        with self.lock:
            known = rhash and self._record_for_hash(rhash) is not None
        if known:
            return self.get_overlay_event(rhash)
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"Replay file not found: {file_path}")
        parsed = self._parse_overlay_file(file_path, handles)
        event = {k: v for k, v in parsed.items() if k != "parser"}
        event["replaydata"] = True
        event["file"] = file_path
        event["hash"] = rhash or ""
        return self._enrich_overlay_event(event, file_path, None)

    def manual_parse_replay(self, file_path: str, save_json: bool = True) -> dict:
        event = self.get_overlay_event_by_file(file_path)
        saved_path = None
        if save_json:
            # Save parsed JSON safely inside dev data dir (never modify user replay folders!)
            exports = self.data_dir / "parsed_replays"
            exports.mkdir(parents=True, exist_ok=True)
            stem = Path(file_path).stem
            out_file = exports / f"{stem}.json"
            out_file.write_text(json.dumps(event, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            saved_path = str(out_file)
        return {"event": event, "saved_json": saved_path}

    def get_statistics(self, filters: dict | None = None) -> dict:
        self._ensure_loaded()
        from copy import copy
        from SCOFunctions.MassReplayAnalysis import calculate_unit_stats, get_masterises
        from SCOFunctions.SC2Dictionaries import CommanderMastery, prestige_names
        from sco_brutal_plus import difficulty, replay_library

        f = filters or {}
        with self.lock:
            all_historic = bool(f.get("all_historic", True))
            base_rows = list(self.analysis.ReplayDataAll if all_historic else self.analysis.ReplayData)
            main_handles = set(self.analysis.main_handles)
            main_names = sorted(self.analysis.main_names or set())
            full_done = sum(1 for r in self.analysis.ReplayDataAll if r.full_analysis)
            full_total = len(self.analysis.ReplayDataAll)
            full_finished = bool(full_total) and full_done == full_total

            # Map hash lookup by file for fastest-run overlay launch
            file_to_hash = {}
            for r in self.analysis.ReplayDataAll:
                file_to_hash[r.file] = r.hash

        # Difficulty filter via sco_brutal_plus.difficulty.stats_rows (identical to v35)
        excluded_diffs = set()
        if not f.get("diff_casual", True):
            excluded_diffs.add("Casual")
        if not f.get("diff_normal", True):
            excluded_diffs.add("Normal")
        if not f.get("diff_hard", True):
            excluded_diffs.add("Hard")
        if not f.get("diff_brutal", True):
            excluded_diffs.add("Brutal")
        include_plus = bool(f.get("diff_brutal_plus", True))
        plus_range = f.get("plus_range") or difficulty.PLUS

        unknown_bplus = sum(1 for r in base_rows if difficulty.plus_level(r) is None)
        filtered_rows = difficulty.stats_rows(base_rows, excluded_diffs, plus_range, include_plus)

        region_filter = set()
        if not f.get("region_na", True):
            region_filter.add("NA")
        if not f.get("region_eu", True):
            region_filter.add("EU")
        if not f.get("region_kr", True):
            region_filter.add("KR")
        if not f.get("region_cn", True):
            region_filter.add("CN")

        def parse_date_bound(val, is_end=False):
            if not val or not isinstance(val, str):
                return None
            clean = val.strip().replace("-", "").replace("/", "")
            if len(clean) == 8 and clean.isdigit():
                return int(clean + ("235959" if is_end else "000000"))
            return None

        mindate = parse_date_bound(f.get("date_from"), is_end=False)
        maxdate = parse_date_bound(f.get("date_to"), is_end=True)
        minlength = int(f.get("min_length") or 0) or None
        maxlength = int(f.get("max_length") or 0) or None
        ally_query = (f.get("player") or "").strip().lower() or None

        view = copy(self.analysis)
        view.ReplayData = filtered_rows
        view.full_analysis_finished = any(r.full_analysis for r in filtered_rows)

        res = view.analyse_replays(
            include_mutations=bool(f.get("type_mutation", True)),
            include_normal_games=bool(f.get("type_normal", True)),
            difficulty_filter=None,
            region_filter=region_filter or None,
            mindate=mindate,
            maxdate=maxdate,
            minlength=minlength,
            maxLength=maxlength,
            sub_15=bool(f.get("sub_15", True)),
            over_15=bool(f.get("over_15", True)),
            include_both_main=bool(f.get("dual_main", False)),
            player=ally_query,
            winsonly=bool(f.get("wins_only", False)),
        )

        # Serialize MapData
        maps_out = []
        wins_total = 0
        losses_total = 0
        for map_name, md in sorted((res.get("MapData") or {}).items()):
            w = int(md.get("Victory", 0))
            l = int(md.get("Defeat", 0))
            wins_total += w
            losses_total += l
            tot = w + l
            avg_t = md.get("average_victory_time", 999999)
            fast = md.get("Fastest") or {"length": 999999}
            fast_out = None
            if len(fast) > 1 and fast.get("players"):
                pl = fast["players"]
                first, second = pl[0], pl[1]
                ordered = (first, second) if first.get("handle") in main_handles else (second, first)

                def pack_fast_player(p):
                    cmd = p.get("commander") or ""
                    p_idx = int(p.get("prestige") or 0)
                    p_name = prestige_names.get(cmd, {}).get(p_idx, "")
                    m_vals = list(p.get("masteries") or ())
                    m_names = list(CommanderMastery.get(cmd, ()))
                    return {
                        "name": p.get("name") or "",
                        "commander": cmd,
                        "prestige": p_idx,
                        "prestige_name": p_name,
                        "apm": p.get("apm", 0),
                        "masteries": m_vals,
                        "mastery_names": m_names,
                    }

                f_file = fast.get("file") or ""
                fast_out = {
                    "length": fast.get("length"),
                    "file": f_file,
                    "hash": file_to_hash.get(f_file, ""),
                    "enemy_race": fast.get("enemy_race") or "",
                    "date": fast.get("date") or "",
                    "difficulty": fast.get("difficulty") or "",
                    "p1": pack_fast_player(ordered[0]),
                    "p2": pack_fast_player(ordered[1]),
                }
            maps_out.append({
                "map_name": map_name,
                "wins": w,
                "losses": l,
                "total": tot,
                "winrate": (w / tot) if tot else 0.0,
                "average_victory_time": None if avg_t == 999999 else avg_t,
                "fastest_time": None if fast.get("length", 999999) == 999999 else fast.get("length"),
                "frequency": md.get("frequency", 0.0),
                "bonus": md.get("bonus", 0.0),
                "fastest": fast_out,
            })

        # Serialize CommanderData & AllyCommanderData
        def serialize_commanders(cd: dict) -> dict:
            rows = []
            summary = None
            for cmd, d in (cd or {}).items():
                row = {
                    "commander": cmd,
                    "frequency": float(d.get("Frequency", 0.0)),
                    "wins": int(d.get("Victory", 0)),
                    "losses": int(d.get("Defeat", 0)),
                    "winrate": float(d.get("Winrate", 0.0)),
                    "median_apm": float(d.get("MedianAPM", 0.0)),
                    "kill_fraction": float(d.get("KillFraction", 0.0)),
                }
                if cmd == "any":
                    summary = row
                else:
                    m_names = list(CommanderMastery.get(cmd, ()))
                    m_dict = d.get("Mastery") or {}
                    row["masteries"] = [
                        {"index": i, "name": m_names[i] if i < len(m_names) else f"#{i+1}", "pct": float(m_dict.get(i, 0.0))}
                        for i in range(6)
                    ]
                    p_dict = d.get("Prestige") or {}
                    row["prestiges"] = [
                        {"index": i, "name": prestige_names.get(cmd, {}).get(i, f"P{i}"), "pct": float(p_dict.get(i, 0.0))}
                        for i in range(4)
                    ]
                    rows.append(row)
            rows.sort(key=lambda x: x["commander"])
            return {"rows": rows, "summary": summary}

        # Serialize DifficultyData
        diff_order = ["Casual", "Normal", "Hard", "Brutal", "B+1", "B+2", "B+3", "B+4", "B+5", "B+6"]
        diff_raw = res.get("DifficultyData") or {}
        diffs_out = []
        all_dw = all_dl = 0
        for dk in diff_order:
            if dk in diff_raw:
                w = int(diff_raw[dk]["Victory"])
                l = int(diff_raw[dk]["Defeat"])
                all_dw += w
                all_dl += l
                diffs_out.append({
                    "key": dk,
                    "label": dk.replace("B+", "Brutal+"),
                    "wins": w,
                    "losses": l,
                    "winrate": float(diff_raw[dk]["Winrate"]),
                })
        diff_summary = {
            "wins": all_dw,
            "losses": all_dl,
            "winrate": (all_dw / (all_dw + all_dl)) if (all_dw + all_dl) else None,
        }

        # Serialize RegionData
        regions_out = []
        for reg, rd in sorted((res.get("RegionData") or {}).items()):
            prest = rd.get("prestiges") or {}
            max_com = sorted(rd.get("max_com") or ())
            regions_out.append({
                "region": reg,
                "frequency": float(rd.get("frequency", 0.0)),
                "wins": int(rd.get("Victory", 0)),
                "losses": int(rd.get("Defeat", 0)),
                "winrate": float(rd.get("winrate", 0.0)),
                "max_asc": int(rd.get("max_asc", 0)),
                "prestiges_total": sum(int(v) for v in prest.values()),
                "prestiges_max": 54,
                "prestiges_detail": [{"commander": k, "count": int(v)} for k, v in sorted(prest.items())],
                "max_com": max_com,
                "max_com_count": len(max_com),
            })

        # Serialize UnitData (matching upstream MUserInterface.UnitStats & AmonUnitStats filters)
        units_raw = res.get("UnitData")
        units_out = None
        if isinstance(units_raw, dict):
            def serialize_side_units(side_dict: dict) -> dict:
                out = {}
                for cmd, umap in sorted((side_dict or {}).items()):
                    cnt = int(umap.get("count", 0))
                    u_rows = []
                    u_sum = None
                    for uname, ud in umap.items():
                        if uname == "count":
                            continue
                        if uname == "sum":
                            u_sum = {
                                "unit": "sum",
                                "created": ud.get("created", 0),
                                "made": float(ud.get("made", 1.0)),
                                "lost": ud.get("lost", 0),
                                "lost_percent": ud.get("lost_percent"),
                                "kills": ud.get("kills", 0),
                                "kd": ud.get("KD"),
                                "kill_percentage": float(ud.get("kill_percentage") or 0.0),
                            }
                            continue
                        if uname in {"Primal Hive", "Primal Warden", "Archangel"}:
                            continue
                        if (cmd == "Karax" and uname == "Disruptor") or (cmd != "Stukov" and uname == "Brood Queen") or (cmd != "Tychus" and uname == "Auto-Turret"):
                            continue
                        if ud.get("created") == 0 or (cmd in {"Tychus", "Vorazun", "Zeratul", "Abathur"} and uname in {"Broodling", "Infested Terran"}):
                            continue
                        u_rows.append({
                            "unit": uname,
                            "created": ud.get("created", 0),
                            "made": float(ud.get("made") or 0.0),
                            "lost": ud.get("lost", 0),
                            "lost_percent": ud.get("lost_percent"),
                            "kills": ud.get("kills", 0),
                            "kd": ud.get("KD"),
                            "kill_percentage": float(ud.get("kill_percentage") or 0.0),
                        })
                    u_rows.sort(key=lambda x: x["unit"])
                    out[cmd] = {"count": cnt, "summary": u_sum, "rows": u_rows}
                return out

            amon_raw = units_raw.get("amon") or {}
            amon_sum = None
            amon_rows = []
            for uname, ud in amon_raw.items():
                entry = {
                    "unit": uname,
                    "created": ud.get("created", 0),
                    "lost": ud.get("lost", 0),
                    "kills": ud.get("kills", 0),
                    "kd": ud.get("KD", 0),
                }
                if uname == "sum":
                    amon_sum = entry
                else:
                    amon_rows.append(entry)
            units_out = {
                "main": serialize_side_units(units_raw.get("main") or {}),
                "ally": serialize_side_units(units_raw.get("ally") or {}),
                "amon": {"summary": amon_sum, "rows": amon_rows},
            }

        return {
            "games_count": int(res.get("games", 0)),
            "wins_total": wins_total,
            "losses_total": losses_total,
            "main_names": main_names,
            "unknown_bplus_count": unknown_bplus,
            "maps": maps_out,
            "my_commanders": serialize_commanders(res.get("CommanderData") or {}),
            "ally_commanders": serialize_commanders(res.get("AllyCommanderData") or {}),
            "difficulties": diffs_out,
            "difficulty_summary": diff_summary,
            "mixed_difficulty_games": res["mixed_difficulty_games"],
            "regions": regions_out,
            "units": units_out,
            "full_analysis": {
                "done": full_done,
                "total": full_total,
                "finished": full_finished,
                "running": self.full_analysis_running,
                "status_text": self.full_analysis_status_text,
            },
        }

    def dump_replay_data(self) -> dict:
        self._ensure_loaded()
        out_path = self.data_dir / "replay_data_dump.json"
        with self.lock:
            data = {r.hash: r._asdict() for r in self.analysis.ReplayDataAll}
        out_path.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
        return {"path": str(out_path), "count": len(data)}

    def control_full_analysis(self, action: str) -> dict:
        self._ensure_loaded()
        with self.lock:
            done = sum(1 for r in self.analysis.ReplayDataAll if r.full_analysis)
            total = len(self.analysis.ReplayDataAll)
            if action == "pause":
                self.full_analysis_stop.set()
                self.analysis.closing = True
                return {"running": self.full_analysis_running, "done": done, "total": total, "finished": done == total and total > 0}
            if action == "start" and not self.full_analysis_running:
                if done >= total:
                    self.analysis.full_analysis_finished = True
                    return {"running": False, "done": done, "total": total, "finished": True}
                self.full_analysis_running = True
                self.full_analysis_stop.clear()
                self.analysis.closing = False

                threading.Thread(target=self._run_full_analysis, name="full-analysis-worker", daemon=True).start()
            return {"running": self.full_analysis_running, "done": done, "total": total, "finished": done == total and total > 0}

    def _run_full_analysis(self):
        changed = 0
        try:
            from SCOFunctions.ReplayAnalysis import parse_and_analyse_replay
            with self.lock:
                targets = [r for r in self.analysis.ReplayDataAll if not r.full_analysis]
                generation = self.backfill.generation
            for record in targets:
                if not self.backfill.reserve_full_analysis(generation):
                    break
                try:
                    with self.lock:
                        if generation != self.backfill.generation:
                            break
                        # A priority job may have completed while we waited.
                        if not any(r is record for r in self.analysis.ReplayDataAll):
                            continue
                        handles = set(self.analysis.main_handles)
                    if not os.path.isfile(record.file):
                        continue
                    parsed = parse_and_analyse_replay(record.file, handles)
                    if not isinstance(parsed, dict) or len(parsed) <= 1:
                        continue
                    with self.lock:
                        if generation != self.backfill.generation:
                            break
                        formatted = self.analysis.format_data(parsed)
                        if formatted is None or not self.analysis.replay_entry_valid(formatted):
                            continue
                        updated_row = self._commit_formatted_record(formatted)
                        changed += 1
                        if changed % 5 == 0:
                            self.analysis.save_cache()
                        done = sum(r.full_analysis for r in self.analysis.ReplayDataAll)
                        total = len(self.analysis.ReplayDataAll)
                    if updated_row is not None:
                        send_json({"event": "game_updated", "hash": updated_row["hash"], "replay": updated_row})
                    send_json({"event": "full_analysis_progress", "done": done, "total": total,
                               "finished": done >= total, "running": True})
                except Exception as exc:
                    # An unsupported or damaged replay must not abort the remaining files.
                    self._append_log(f"Full analysis skipped one replay: {type(exc).__name__}")
                finally:
                    with self.backfill.cond:
                        self.backfill.full_slot = False
                        self.backfill.cond.notify_all()
        finally:
            with self.lock:
                if changed % 5:
                    self.analysis.save_cache()
                self.full_analysis_running = False
                done = sum(r.full_analysis for r in self.analysis.ReplayDataAll)
                total = len(self.analysis.ReplayDataAll)
                self.analysis.full_analysis_finished = done >= total and total > 0
                with self.backfill.cond:
                    self.backfill.cond.notify_all()
                send_json({"event": "full_analysis_progress", "done": done, "total": total,
                           "finished": self.analysis.full_analysis_finished, "running": False})

    def get_weeklies(self) -> dict:
        self._ensure_loaded()
        from SCOFunctions.SC2Dictionaries import weekly_mutations

        with self.lock:
            weekly_data = self.analysis.get_weekly_data()
            file_to_hash = {r.file: r.hash for r in self.analysis.ReplayDataAll}

        items = []
        completed = 0
        for idx, (mut_name, spec) in enumerate(weekly_mutations.items(), start=1):
            wd = weekly_data.get(mut_name) or {}
            wins = int(wd.get("wins", 0))
            losses = int(wd.get("losses", 0))
            if wins > 0:
                completed += 1
            files = list(wd.get("files") or [])
            replays = [
                {"file": fp, "hash": file_to_hash.get(fp, "")}
                for fp in files
            ]
            items.append({
                "index": idx,
                "name": mut_name,
                "map": spec["map"],
                "mutators": sorted(spec["mutators"]),
                "wins": wins,
                "losses": losses,
                "winrate": float(wd.get("winrate", 0.0)),
                "diff": wd.get("diff", "None"),
                "files": files,
                "replays": replays,
            })

        return {
            "items": items,
            "completed": completed,
            "total": len(items),
        }

    def get_players(self) -> dict:
        self._ensure_loaded()
        from SCOFunctions.HelperFunctions import get_region, get_time_difference
        import player_rows

        with self.lock:
            rows = player_rows.build(
                self.analysis.ReplayData,
                self.analysis.main_handles,
                self.analysis.main_names or (),
                self.settings.get("own_handles") or (),
                dict(self.settings.get("player_notes") or {}),
            )
            notes = self.settings.get("player_notes") or {}
            notes_count = sum(1 for v in notes.values() if isinstance(v, str) and v.strip())
            # Optional extra: the list must still open when the ally index is not ready.
            ally_games = getattr(getattr(self, "ally_index", None), "games", None) or {}

        for row in rows:
            # The ally card is kept per name and leaves some games out (lower difficulties,
            # games that ended at once), so not every row has one. Prefer the current name.
            row["ally_name"], row["ally_games"] = "", 0
            if not row["is_main"]:
                for name in [item["name"] for item in row["names"]] or [row["name"]]:
                    count = len(ally_games.get(name.casefold(), ()))
                    if count:
                        row["ally_name"], row["ally_games"] = name, count
                        break
            row["region"] = get_region(row["handle"]) if row["handle"] else ""
            row["last_ago"] = get_time_difference(row["last_date"])
            for item in row["names"]:
                item["last_ago"] = get_time_difference(item["last_date"])
            # One entry: the account this row stands for. Kept as a list for older callers.
            row["handles"] = [{"handle": row["handle"], "region": row["region"]}] if row["handle"] else []

        return {
            "players": rows,
            "total": len(rows),
            "notes_count": notes_count,
            "player_notes_migrated": int(self.import_info.get("player_notes_migrated", 0)),
        }

    def save_player_note(self, player: str, note: str, handle: str = "") -> dict:
        if not player or not isinstance(player, str):
            raise ValueError("Invalid player name")
        cleaned = str(note or "").strip()
        with self.lock:
            notes = dict(self.settings.get("player_notes") or {})
            if cleaned:
                notes[player] = cleaned
            else:
                notes.pop(player, None)
            if handle and isinstance(handle, str):
                # The row shows a note written under an earlier name of this account. Once the
                # row is edited, the current name holds the note and the old copies go away.
                import player_rows
                for old in player_rows.exclusive_names(self.analysis.ReplayData, handle) - {player}:
                    notes.pop(old, None)
            previous = self.settings["player_notes"]
            self.settings["player_notes"] = notes
            try:
                self._write_settings_locked()
            except Exception:
                self.settings["player_notes"] = previous
                raise
            return {
                "player": player,
                "note": cleaned,
                "notes_count": len(notes),
            }

    def read_replay_factors_direct(self, file_path: str) -> dict:
        """Direct RPC to unmodified sco_brutal_plus.replay_factors.read_replay_factors."""
        from sco_brutal_plus.replay_factors import read_replay_factors
        return read_replay_factors(file_path)

    def handle_request(self, req: dict) -> dict:
        method = req.get("method")
        params = req.get("params") or {}
        if method == "ping":
            return {"pong": True, "pid": os.getpid(), "data_dir": str(self.data_dir)}
        if method == "get_settings":
            with self.lock:
                return telemetry.public_settings(self.settings)
        if method == "update_check":
            self.updates.start(params.get("manual") is True)
            return {"ok": True}
        if method == "feedback_status":
            return self.feedback.status()
        if method == "feedback_preview":
            return self.feedback.preview(params.get("hardware"))
        if method == "feedback_send":
            return self.feedback.start(params.get("form"), params.get("hardware"))
        if method == "error_report_send":
            return self.errors.send_last()
        if method == "telemetry_hardware":
            with self.lock:
                self.upload.hardware = params.get("hardware") or {}
                self.upload.wake.set()
            return {"ok": True}
        if method in ("telemetry_status", "telemetry_preview", "telemetry_forget"):
            self._ensure_loaded()
            if method == "telemetry_status":
                return self.upload.status()
            if method == "telemetry_preview":
                return self.upload.preview()
            return self.upload.forget()
        if method == "save_settings":
            return self.save_settings(params)
        if method == "reset_settings":
            return self.reset_settings()
        if method == "get_games":
            return self.get_games()
        if method == "get_statistics":
            return self.get_statistics(params)
        if method == "get_self_comparison":
            self._ensure_loaded()
            with self.lock:
                self._self_comparison_requested = True
                return self.ally_index.self_comparison()
        if method == "get_weeklies":
            return self.get_weeklies()
        if method == "get_players":
            return self.get_players()
        if method == "save_player_note":
            return self.save_player_note(params.get("player", ""), params.get("note", ""), params.get("handle", ""))
        if method == "dump_replay_data":
            return self.dump_replay_data()
        if method == "full_analysis":
            return self.control_full_analysis(params.get("action", "status"))
        if method == "get_game_chat":
            return self.get_game_chat(params["hash"])
        if method == "get_replay_ally_summary":
            return self.get_replay_ally_summary(params.get("hash"))
        if method == "get_player_ally_summary":
            return self.get_player_ally_summary(params.get("name"), params.get("handle"))
        if method == "get_overlay_event":
            return self.get_overlay_event(params["hash"])
        if method == "get_overlay_event_by_file":
            return self.get_overlay_event_by_file(params["path"])
        if method == "manual_parse_replay":
            return self.manual_parse_replay(params["path"], bool(params.get("save_json", True)))
        if method == "read_replay_factors":
            return self.read_replay_factors_direct(params["path"])
        if method == "get_monitor_status":
            self._ensure_loaded()
            return self.monitor.status()
        if method == "set_watch_dir":
            self._ensure_loaded()
            return self.monitor.set_watch_dir(params.get("path", ""))
        if method == "get_last_player_winrates":
            with self.lock:
                reason = self.last_ally_reason
                if reason == "not_started" and not self.settings.get("show_player_winrates", True):
                    reason = "disabled"
                return {"data": self.last_ally_playerdata, "reason": reason}
        if method == "prioritize_replay_analysis":
            self._ensure_loaded()
            queued = self.backfill.prioritize(str(params.get("hash") or ""))
            return {"queued": queued, "status": self.backfill.status()}
        if method == "get_backfill_status":
            self._ensure_loaded()
            return self.backfill.status()
        if method == "get_hidden_features_status":
            aom_ready = bool((self.settings.get("aom_account") or "").strip() and (self.settings.get("aom_secret_key") or "").strip())
            return {
                "web_upload_aom": {"configured": aom_ready},
                "fast_expand": self.fast_expand_mgr.status(),
                "twitchbot": self.twitch_bot.status(),
            }
        if method == "test_aom_upload_dry_run":
            return upload_to_aom(
                params.get("path", ""),
                params.get("replay_dict") or {"map_name": "Oblivion Express", "parser": {"isBlizzard": True}},
                self.settings,
                log_fn=self._append_log,
                dry_run=True,
            )
        raise ValueError(f"Unknown method: {method}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--no-import", action="store_true")
    args = parser.parse_args()

    if args.parent_pid:
        watch_parent_pid(args.parent_pid)

    data_dir = args.data_dir or default_dev_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    crash_log = open(log_dir(data_dir) / "sidecar_crash.log", "a", encoding="utf-8")
    faulthandler.enable(file=crash_log, all_threads=True)

    def _log_exc(exc_type, exc_val, exc_tb):
        crash_log.write(f"\n=== UNCAUGHT EXCEPTION ts={int(time.time())} pid={os.getpid()} ===\n")
        traceback.print_exception(exc_type, exc_val, exc_tb, file=crash_log)
        crash_log.flush()

    sys.excepthook = _log_exc
    if hasattr(threading, "excepthook"):
        def _thread_exc(a):
            _log_exc(a.exc_type, a.exc_value, a.exc_traceback)
            if engine is not None and a.exc_value is not None:
                engine.errors.capture(a.exc_value)
        threading.excepthook = _thread_exc

    engine = None
    engine = SidecarEngine(data_dir, allow_import=not args.no_import)
    engine.errors.check_crash(log_dir(data_dir) / "crash_trace.txt")
    send_json({"event": "ready", "pid": os.getpid(), "data_dir": str(engine.data_dir)})

    last_error = None
    for raw_line in sys.stdin:
        req = None
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            if req.get("method") == "shutdown":
                engine.updates.stopped.set()
                engine.feedback.stop()
                engine.errors.stop()
                engine.upload.stop()
                engine.backfill.stop()
                engine.monitor.stop()
                engine.twitch_bot.stop()
                send_json({"id": req_id, "ok": True, "result": {"bye": True}})
                break
            result = engine.handle_request(req)
            send_json({"id": req_id, "ok": True, "result": result})
        except Exception as exc:
            detail = traceback.format_exc()
            method = req.get("method") if isinstance(req, dict) else None
            # Replays the user picked by hand may simply be damaged. That is not a fault of the app.
            if not (isinstance(exc, ValueError) and method in (
                    "get_overlay_event", "get_overlay_event_by_file", "manual_parse_replay")):
                engine.errors.capture(exc)
            if detail != last_error:  # The page repeats a failing request every few seconds.
                last_error = detail
                engine._append_log(f"Request failed: {method}\n{detail}")
            send_json({
                "id": req_id,
                "ok": False,
                "error": str(exc),
                "traceback": traceback.format_exc(),
            })
    engine.updates.stopped.set()
    engine.feedback.stop()
    engine.upload.stop()
    engine.backfill.stop()
    engine.monitor.stop()
    engine.twitch_bot.stop()


if __name__ == "__main__":
    main()
