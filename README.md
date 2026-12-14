**English** | [简体中文](README.zh-CN.md)

# CXL Coop Analyzer

StarCraft II Co-op Missions replay analyzer and in-game post-match overlay. Forked from Maguro's SCO v2.48 (GPL-3.0); the Brutal+ seed reconstruction algorithm is provided by bbx.

Current version: **2026.12.14**

## Quick Start

1. **Portable**: Extract the release zip to **any folder** (Unicode and spaces supported) and run `CXLCoopAnalyzer.exe`. Keep `sidecar\` and `sidecar_runtime\` next to the executable.
2. **First-launch verified backup**:
   - Uses `%LOCALAPPDATA%\CXLCoopAnalyzer\` for replay cache, Brutal+ factor evidence, player notes and settings.
   - If legacy v35 data exists, the first launch makes a full sibling backup `CXLCoopAnalyzer.v35_backup_YYYYMMDD_HHMMSS\` and verifies every file's SHA-256 before writing anything. The backup runs once only.
   - To start with Windows, tick **Settings → General → Start with Windows**; the app points autostart at the new EXE and disables the legacy entry.
3. **Overlay & hotkeys**:
   - The post-game overlay pops up automatically after a match, or select any game in the Games list and click **Show overlay**.
   - Default show/hide hotkey: **`Ctrl+\`** (all 6 hotkeys can be changed under **Settings → Hotkeys**).
   - Scales automatically across 1080p / 1440p / 4K and Windows DPI settings, with an independent **Overlay size** slider (`70%–200%`) in Settings.
4. **WebView2 Runtime (older Windows 10)**:
   - Built into Windows 11 and updated Windows 10; no installer is bundled. If it is missing, the app shows a prompt linking to `https://developer.microsoft.com/microsoft-edge/webview2/`.
5. **Crash / bug logs**:
   - In `%LOCALAPPDATA%\CXLCoopAnalyzer\`: `Logs.txt`, `sidecar_stderr.log`, `sidecar_crash.log`, `crash_trace.txt` (also reachable via **Links → Debug window**).

## Changelog

### 2026.12.14

- **Hide masteries on overlay** is available under **Settings → Overlay**. Turn it on to hide both players' mastery names and points in the live overlay and its screenshots. The setting is off by default and persists across restarts. Game details and statistics still show masteries.

### 2026.12.09.3

- **No more empty `%LOCALAPPDATA%\com.cxlcoop.analyzer` folder**: all WebView2 data lives in `%LOCALAPPDATA%\CXLCoopAnalyzer\webview2`. The empty folder left by earlier versions can be deleted.
- **Source code on GitHub**: the release no longer bundles `source.zip`; the source is in this repository, with a tag for each release (e.g. `v2026.12.09.3`).

### 2026.12.09.2

- **Auto kill-share backfill**: a low-priority background worker fills in missing kill shares, newest games first. It pauses during an active SC2 match, prioritizes the game you click, and updates the list row, detail panel and overlay in place. Toggle under **Settings → General → Auto-fill kill data**. Games without a local replay or with zero kills show `—` with a tooltip explaining why.
- **Smooth overlay fade**: `1000 ms` ease-out fade-in and `500 ms` ease-in fade-out on every path (hotkey, button, post-game popup, auto-hide). Toggling mid-fade reverses smoothly; screenshots capture the fully opaque frame; click-through is unaffected.

## License & Credits

- Licensed under the **GNU General Public License v3.0** (see `LICENSE`). Complete corresponding source code: https://github.com/cxl99999/CXLCoopAnalyzer (tag `v2026.12.14` for this release).
- Forked from **Maguro's StarCraft II Coop Overlay (SCO) v2.48**: https://github.com/FluffyMaguro/SC2_Coop_Overlay
- Brutal+ replay seed reconstruction algorithm provided by **bbx**.
- Full third-party notices in `THIRD_PARTY_NOTICES.txt`.
