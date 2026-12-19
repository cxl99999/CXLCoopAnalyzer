**English** | [简体中文](README.zh-CN.md)

# CXL Coop Analyzer

StarCraft II Co-op Missions replay analyzer and in-game post-match overlay. Forked from Maguro's SCO v2.48 (GPL-3.0); the Brutal+ seed reconstruction algorithm is provided by bbx.

Current version: **2026.12.19.3**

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

### 2026.12.19.3

- The new “Support me” link in the lower-left corner opens the support section of the website.

### 2026.12.19.2

- The main window opens in your saved font size, theme and language. If the engine starts slowly, the app shows a notice and retries. Language changes, player notes, locating files and light theme readability have been fixed.
- Search by date, difficulty or result. Narrow windows keep the map, players and duration visible. Statistics sort by displayed name and explain how many mixed-difficulty games the difficulty table omits.
- Two recordings of one match share a single entry and session result. The second recording keeps player order, session totals and the fastest-time badge intact. Older files are imported in the background. Switching folders refreshes the list and statistics.
- Overlay controls and double-click switching have been fixed. Ally info stays visible when results close automatically. Hiding the overlay manually closes both. Custom and [MM] maps still show results without adding a library entry or changing the session record.
- Fixed automatic full analysis, logging and desktop shortcuts in Chinese paths. With Windows startup enabled, the app repairs missing entries or targets and updates older versions. Isolated test copies no longer block normal startup.

### 2026.12.18.2

- Fixed ally lookup in custom replay folders. When local account handles are unavailable, the opening summary, shortcut and home page use known local names. Available handles still take priority to distinguish players with the same name.

### 2026.12.18

- Select a co-op replay on the home page and click **Ally info** to see your ally’s history, notes and early departures. The live popup, hotkey and home page share the same stats and show early departures by your ally and losses within five minutes with no record of the ally leaving first. Brutal, Brutal+ 1–6, weekly mutations and custom games with mutators count, even in short games. You can still look up allies from archived games and games excluded by difficulty or inactivity. The popup explains why the selected game was excluded. Hover over a disabled button to see why it is unavailable.
- The player info shortcut still recalls the ally from your current or most recent live game.

### 2026.12.17.2

- Pause background work during loading and play, including brief client timeouts. Resume after confirming the lobby even when the last roster persists. Ignore stale lobby summaries.
- Show folder checks, import new replays as they are found and refresh statistics in batches. Skip unchanged failures and known copies. Check the new folder when switching accounts.
- Match Windows shortcut registration on different keyboard layouts, explain input method issues and keep the default toggle available if the background service fails. Show the ally's name on first meeting and simplify the redundancy percentage.

### 2026.12.17

- At startup, import missed co-op replays in the background, newest first. Imports pause while a game loads or runs and resume afterward without opening the results overlay.
- Recognize local accounts and past names from account folders and replays. Skip the popup when both players are local or the local player is unknown. Keep shared games, results, performance, early departures and notes in the summary. Hide the rating and confidence for now.
- Use **Show player info** to recall the latest summary. Settings now reports save and registration problems. Use **Test** to see why a summary is unavailable.

### 2026.12.16

- The opening ally summary includes shared games, commander comparisons, early departures and a rating with sample size and confidence. First-time allies get a short notice and any saved note. Comparisons use the commander from each past game. The live API cannot identify the current commander or distinguish identical player names.
- Full analysis adds estimated effective actions, redundancy, workers at six minutes, expansion start and idle intervals. Existing caches remain usable. The first upgrade creates a timestamped cache backup beside the data folder. Disable automatic processing under **Settings → General → Auto-fill kills and ally stats**.

### 2026.12.14

- **Hide masteries on overlay** is available under **Settings → Overlay**. Turn it on to hide both players' mastery names and points in the live overlay and its screenshots. The setting is off by default and persists across restarts. Game details and statistics still show masteries.

### 2026.12.09.3

- **No more empty `%LOCALAPPDATA%\com.cxlcoop.analyzer` folder**: all WebView2 data lives in `%LOCALAPPDATA%\CXLCoopAnalyzer\webview2`. The empty folder left by earlier versions can be deleted.
- **Source code on GitHub**: the release no longer bundles `source.zip`; the source is in this repository, with a tag for each release (e.g. `v2026.12.09.3`).

### 2026.12.09.2

- **Auto kill-share backfill**: a low-priority background worker fills in missing kill shares, newest games first. It pauses during an active SC2 match, prioritizes the game you click, and updates the list row, detail panel and overlay in place. Toggle under **Settings → General → Auto-fill kill data**. Games without a local replay or with zero kills show `—` with a tooltip explaining why.
- **Smooth overlay fade**: `1000 ms` ease-out fade-in and `500 ms` ease-in fade-out on every path (hotkey, button, post-game popup, auto-hide). Toggling mid-fade reverses smoothly; screenshots capture the fully opaque frame; click-through is unaffected.

## License & Credits

- Licensed under the **GNU General Public License v3.0** (see `LICENSE`). Complete corresponding source code: https://github.com/cxl99999/CXLCoopAnalyzer (tag `v2026.12.19.3` for this release).
- Forked from **Maguro's StarCraft II Coop Overlay (SCO) v2.48**: https://github.com/FluffyMaguro/SC2_Coop_Overlay
- Brutal+ replay seed reconstruction algorithm provided by **bbx**.
- Full third-party notices in `THIRD_PARTY_NOTICES.txt`.
