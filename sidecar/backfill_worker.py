"""Dedicated low-priority background replay full-analysis worker process.

Spawned by sidecar/server.py with BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW and `-B -I -X utf8 -u`
so full replay parsing never contends with the main sidecar GIL or UI IPC, writes 0 .pyc files,
shows 0 console windows, and exits automatically when its parent exits.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import redirect_stdout
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import pickle
import sys
import threading
import traceback

IPC_OUT = sys.stdout
sys.stdout = sys.stderr

SIDECAR_DIR = Path(__file__).resolve().parent
if str(SIDECAR_DIR) not in sys.path:
    sys.path.insert(0, str(SIDECAR_DIR))


def watch_parent_pid(pid: int) -> None:
    if os.name != "nt" or not pid or pid <= 0:
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000 | 0x1000, False, pid)
    if not handle:
        os._exit(0)

    def _wait():
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
        kernel.CloseHandle(handle)
        os._exit(0)

    threading.Thread(target=_wait, name="backfill-parent-watchdog", daemon=True).start()


def send_json(obj: dict) -> None:
    IPC_OUT.write(json.dumps(obj, ensure_ascii=False) + "\n")
    IPC_OUT.flush()


def inspect_replays(entries):
    """Cheap metadata pass for offline files. Report stable parser failures, never cache files mid-write."""
    from SCOFunctions.HelperFunctions import get_hash
    from SCOFunctions.S2Parser import s2_parse_replay
    from sco_brutal_plus.replay_files import file_stamp, online_file

    found = []
    for path, stamp in entries:
        try:
            info = os.stat(path)
            if not online_file(info) or file_stamp(info) != tuple(stamp):
                continue
            digest = get_hash(path)
            try:
                with redirect_stdout(None):
                    replay = s2_parse_replay(path, parse_events=False, onlyBlizzard=True)
                coop = bool(replay and len(replay["players"]) >= 3 and
                            all(replay["players"][p].get("commander") for p in (1, 2)))
            except ZeroDivisionError:
                coop = False  # Duration = 0 in aborted games.
            except Exception:
                coop = None  # Inspect failed on these bytes at this path.
            if digest and file_stamp(os.stat(path)) == tuple(stamp):
                found.append((path, digest, coop))
        except Exception:
            continue
    return found


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parent-pid", type=int, default=0)
    ap.add_argument("--data-dir", type=Path, required=True)
    args = ap.parse_args()

    if args.parent_pid:
        watch_parent_pid(args.parent_pid)

    os.chdir(str(SIDECAR_DIR))
    from SCOFunctions import MFilePath, MLogging

    MLogging.Logger.LOGGING = False
    MFilePath.truePath = lambda name: str(args.data_dir / Path(name))
    MFilePath.innerPath = lambda name: str(Path(name) if Path(name).is_absolute() else (SIDECAR_DIR / Path(name)))

    from SCOFunctions import MassReplayAnalysis as mra
    from SCOFunctions.ReplayAnalysis import parse_and_analyse_replay

    # Lightweight helper instance for format_data() & replay_entry_valid()
    helper = mra.mass_replay_analysis.__new__(mra.mass_replay_analysis)
    send_json({"event": "ready", "pid": os.getpid()})

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        cmd = req.get("cmd")
        if cmd == "shutdown":
            send_json({"ok": True, "bye": True})
            break
        if cmd == "inspect":
            send_json({"ok": True, "found": inspect_replays(req["entries"])})
            continue
        if cmd == "analyze":
            fp = req.get("file") or ""
            handles = set(req.get("handles") or [])
            try:
                if not fp or not os.path.isfile(fp):
                    send_json({"ok": False, "error": "file_missing", "file": fp})
                    continue
                # The upstream logger prints replay paths even with file logging off.
                # NDJSON uses IPC_OUT directly, so silence its console prints only.
                with redirect_stdout(None):
                    parsed = parse_and_analyse_replay(fp, handles)
                if not isinstance(parsed, dict) or len(parsed) <= 1 or not parsed.get("parser"):
                    send_json({"ok": False, "error": "parse_failed", "file": fp})
                    continue
                formatted = helper.format_data(parsed)
                if formatted is None or not helper.replay_entry_valid(formatted):
                    send_json({"ok": False, "error": "invalid_record", "file": fp})
                    continue
                blob = base64.b64encode(pickle.dumps(formatted, protocol=pickle.HIGHEST_PROTOCOL)).decode("ascii")
                send_json({"ok": True, "file": fp, "hash": formatted.hash, "record_b64": blob})
            except Exception as exc:
                send_json({
                    "ok": False,
                    "file": fp,
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                })


if __name__ == "__main__":
    main()
