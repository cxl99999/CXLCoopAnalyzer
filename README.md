**English** | [简体中文](README.zh-CN.md)

# CXL Coop Analyzer

StarCraft II Co-op Missions replay analyzer and in-game post-match overlay. Forked from Maguro's SCO v2.48 (GPL-3.0); the Brutal+ seed reconstruction algorithm is provided by bbx.

Current version: **2026.12.20**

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

## Ally card

The card appears at the start of a game or when you select a game and click **Ally info**. It shows your shared results, kill shares, your ally’s effective APM and any note you saved. Turn on **Show detailed stats on the ally card** under **Settings → Overlay** for commanders, army value and more.

Your ally’s effective APM is weighted by game duration. The typical value for a commander uses the median across other allies in your local replays, counting each ally once. With fewer allies using that commander, the estimate leans more toward the overall median. If your ally used several commanders, the card weights their typical values by game duration too. With fewer than 10 other allies with usable data, the card shows only your ally’s effective APM. Typical values stay on your device and are never uploaded.

**Relative level** compares your ally’s contributions with yours on a scale of 1 to 5. A 3 means about the same as you. AI-generated, for reference only. It compares past contributions with yours and is not a rating of the player.

The estimate and confidence appear after one game together with comparable data. The number in parentheses counts games with usable data. Fewer games mean lower confidence, and short games count less toward confidence. Without comparable data, no estimate is shown. The level, confidence and game count stay on this device and are never uploaded. To hide them, turn off **Show relative level** under **Settings → Overlay**.

If the app missed one of your accounts, expand the name in **Players** and check all the accounts listed before choosing **Mark as my account**. This marks every account listed under that name as yours, including for any uploads you enable. Games between your own accounts are excluded from ally statistics. Resetting settings keeps these marks. You can remove them in the same place.

## Statistics

Under **Statistics → My performance**, compare your kill share and effective APM for each commander with results from allies who used the same commander. This table uses the same local games as the ally card, ignores the filters above it and is never uploaded.

## Data upload

**Both options are off by default.** On first launch, including after upgrading from a version without these options, the app asks once. You can choose either, both or neither. Closing the prompt or pressing Esc leaves both off. You can use the analyzer without sharing data.

### Device and usage statistics

This helps the author improve compatibility and performance. Each app version sends at most one snapshot per day. It can include the following information when available.

- App version and language, Windows version, build, architecture and language, and WebView2 version.
- Each display’s resolution and scaling, which is primary and which shows the overlay.
- Computer manufacturer and model, CPU and GPU names, and memory rounded to whole GB.
- Font size, theme, tray and startup preferences, automatic backfill, overlay settings, ally summary preference, and counts of configured hotkeys, local replays and fully analyzed games.
- Time to show the first frame and start the analysis engine, plus error counts by type.
- **Local StarCraft II accounts**, including account IDs, current and previous player names and regions.

### Match records

This option contributes to a searchable co-op history. It includes **your ally’s account ID and name**. Only the author can view the records before public search launches. Players will be able to request that their identity be hidden from public results.

The app sends eligible history, including archived entries, in batches of up to 50 summaries. It then sends new games and can resend a summary after analysis adds details. Only official co-op games with both commanders and both account IDs qualify. Custom maps, `[MM]` maps, spectator recordings and non-co-op games are excluded.

- A replay fingerprint for deduplication, local match time and UTC offset, region, game version, map, result, duration, difficulty, Brutal+ tier, weekly or custom mutation details, mutators, enemy race and army composition.
- When available, a match fingerprint that links different recordings of the same game. It is calculated from lobby data and opening commands and contains no file contents.
- Each player’s slot, account ID, name, whether the account is local, commander, level, prestige, mastery points, APM and kills.
- Analysis status and, where available, bonus objectives, effective APM, redundant action rate, worker count at six minutes and expansion timing.

### Privacy and controls

Uploads go to `https://api.cxlcoop.com` on Cloudflare over HTTPS and pause during loading and play. The service records a country or region code and does not store your IP address. Uploads exclude replay files, chat, player notes, file paths, Windows usernames, computer names, hardware serial numbers, MAC addresses, Twitch or AOM accounts and keys, and actual hotkey combinations.

The first time you opt in, the app generates a random installation ID and key. Both upload types include the app version, send time, installation ID and key. Deletion requests also use the ID and key. Keep `Settings.json` private. The server stores only a hash of the key.

You can manage uploads under **Settings → General → Data upload**.

- Choose **Preview data** even before opting in. It shows the device data, the number of pending match records and one sample if available. The key is masked.
- Turn off either category to stop sending it and clear its pending uploads. Previously uploaded data stays on the server. Resetting settings preserves your choices.
- Choose **Stop uploading and delete my data** and confirm. Both uploads stop immediately. If the service is unavailable, the app retries the deletion later. Once complete, the app clears the installation ID and key. Matches and accounts that other uploads still reference may remain.

## Changelog

### 2026.12.20

- [Data upload](#data-upload) is off by default. On first launch, you can opt in to device statistics and match records separately. Match records include your ally’s account ID and name. In Settings, you can preview the data, stop uploads or delete your uploads.
- **Relative level** compares your ally’s past contributions only with yours. Estimates start after one game with comparable data and show lower confidence with fewer games. They are AI-generated, for reference only, and never uploaded.
- The simpler ally card shows your ally’s effective APM alongside a typical value for the commander. Turn on detailed stats under **Settings → Overlay**.
- The new **My performance** tab in **Statistics** compares kill share and effective APM by commander.
- Expand a name in **Players** to choose **Mark as my account** or **Unmark**.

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
- Recognize local accounts and past names from account folders and replays. Skip the popup when both players are local or the local player is unknown. Keep shared games, results, performance, early departures and notes in the summary. Hide the previous estimate and confidence for now.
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

- Licensed under the **GNU General Public License v3.0** (see `LICENSE`). Complete corresponding source code: https://github.com/cxl99999/CXLCoopAnalyzer (tag `v2026.12.20` for this release).
- Forked from **Maguro's StarCraft II Coop Overlay (SCO) v2.48**: https://github.com/FluffyMaguro/SC2_Coop_Overlay
- Brutal+ replay seed reconstruction algorithm provided by **bbx**.
- Full third-party notices in `THIRD_PARTY_NOTICES.txt`.
