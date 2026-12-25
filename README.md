**English** | [简体中文](README.zh-CN.md)

# CXL Coop Analyzer

StarCraft II Co-op Missions replay analyzer and in-game post-match overlay. Forked from Maguro's SCO v2.48 (GPL-3.0); the Brutal+ seed reconstruction algorithm is provided by bbx.

Current version: **2026.12.26.2**

## What changed from the original SCO?

CXL Coop Analyzer reuses the replay parser of Maguro's SCO 2.48. The post-game overlay, the game list, the Players, Statistics and Weeklies pages, hotkeys, screenshots, player notes, the tray icon and starting with Windows all come from the original. Everything listed below was added or reworked in this fork.

### Brutal+

- **Mutators for the first Brutal+ game.** The original reads Brutal+ mutators only from a restarted game. This fork reconstructs them from the replay with a seed algorithm provided by bbx, so the first game lists every mutator too.
- Each mutator list says where it came from. When the seed result and the events in the replay disagree, the list is flagged for review.
- Checked on every release against 28 replays with known answers.
- Statistics can be filtered by **Brutal+ 1–3** and **Brutal+ 4–6**.

Reconstruction needs an official co-op map, a regular Battle.net lobby, both players on the same Brutal+ tier from 1 to 6, and no extension mod. The China, Asia, Europe and Americas servers are all supported. After a game update changes the co-op data, reconstruction waits for an app version that has checked it.

### Chinese interface

- Switch between English and 简体中文 with one click. The original is English only.
- Maps, mutators, commanders, units, masteries and prestiges have Chinese names.
- All 180 weekly mutations have Chinese names. Search by Chinese name, English name or the original name.

### Weeklies page

- A completion progress bar.
- Filters for all, completed and not completed.
- Icons for 62 official mutators, with full descriptions.

### Ally card

When a game starts, the original shows games played together, win rate, kill share, APM, the most-used commander and your note. This fork extends that into a card built from your local replays.

- Games played together, wins and losses.
- Kill share for your ally and for you.
- Your ally's effective APM, next to a typical value for the same commander.
- How many times your ally left early.
- **Relative level** from 1 to 5, with a confidence level. It compares your ally's past contributions with yours. AI-generated, for reference only. It stays on your device.
- Optional detailed stats: usual commanders and last game together; army value at 8 minutes and kill share, compared with other allies on the same commander, or with all allies when there are too few games; APM, compared with all allies; redundant action rate, workers at 6 minutes, expansion timing and idle periods; and games lost within 5 minutes where your ally was not recorded leaving first.
- An **Ally info** button on the home page shows the same card for the game you select in the list. When a game cannot be looked up, the button is greyed out and says why.
- Only Brutal, Brutal+, weekly mutations and custom mutations are counted. Games between your own accounts are left out.

### Statistics

- **My performance** compares your kill share and effective APM for each commander with allies who played the same commander.

### Replay library

- Replays recorded while the app was closed are imported at the next startup, newest first, with a progress indicator.
- Older replays that lack kill or operation data are completed in the background. The game you click is done first.
- Background work pauses while a game is loading or running.
- Old replays copied into the folder are imported quietly instead of popping up as a new result. Renamed or moved replays are linked again.
- Your accounts and past names are recognised from the account folders and replay paths. You can also mark an account as yours by hand.
- Two recordings of the same match from two of your accounts show as one entry in the game list.

### Overlay

- Scales with screen resolution and Windows display scaling. The size can also be set from 70% to 200%.
- Opacity from 30% to 100%, and a click-through switch.
- **Hide masteries**, for recording and screenshots.
- Screenshots are saved as PNG files with a transparent background.
- Fades are consistent, and switching games no longer flashes the previous one.

### Interface

- A redesigned game list with a kill share bar in every row, and a detail panel with the map banner and commander portraits.
- Dark and light themes on every page. Font size from 85% to 150%.
- Search by date, difficulty and result, and filter by difficulty and region.
- The Players page can show only players with notes, and lists region and win rate per account.
- Hotkey capture warns about conflicts and works with F keys, non-US keyboard layouts and input methods.
- A first-launch language choice.

### Install and upgrade

- On first launch, existing data from the older CXL version is copied to a backup and every file is verified before anything is written.
- If an older copy is still running from another folder, the app tells you to quit it first. If Start with Windows is on and points to a missing or older copy, it is updated to the current one.
- A prompt with a download link appears when the WebView2 runtime is missing.
- Runs from folders with Chinese or Japanese characters or spaces in the path.
- An [update check](#update-check) shows a link when a newer release is out. Nothing is downloaded automatically.

### Under the hood

- The window and overlay are rebuilt on Tauri 2 and the WebView2 runtime that ships with Windows, replacing PyQt5 and its bundled Chromium. Replay parsing still uses the original Python code.
- The download is 17 MB. The latest release of the original, 2.47, is an 85 MB download.
- No console window. Starting the app a second time brings the existing window to the front.
- The overlay window is created only when it is first needed.
- The app opens no local network port, so Windows shows no firewall prompt.

### Also new

- Optional [data upload](#data-upload), off by default, towards a searchable co-op history.
- A [Feedback](#feedback) page that sends your message straight to the author.

### Not carried over

The commander randomizer, performance overlay, Twitch bot, replay upload and fast-expand hints from the original have no interface in this version.

## Quick Start

Choose your language on first launch (English by default) and change it any time at the lower left or in Settings.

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
   - In the `logs` folder next to `CXLCoopAnalyzer.exe` (**Settings → General → Open log folder**), or in `%LOCALAPPDATA%\CXLCoopAnalyzer\logs\` when the program folder is read-only. They contain program and replay paths, which may include your Windows user name: `Logs.txt`, `sidecar_stderr.log`, `sidecar_crash.log`, `crash_trace.txt` (also reachable via **Links → Debug window**).

## Ally card

The card appears at the start of a game or when you select a game and click **Ally info**. It shows your shared results, kill shares, your ally’s effective APM and any note you saved. Turn on **Show detailed stats on the ally card** under **Settings → Overlay** for commanders, army value and more.

Your ally’s effective APM is weighted by game duration. The typical value for a commander uses the median across other allies in your local replays, counting each ally once. With fewer allies using that commander, the estimate leans more toward the overall median. If your ally used several commanders, the card weights their typical values by game duration too. With fewer than 10 other allies with usable data, the card shows only your ally’s effective APM. Typical values stay on your device and are never uploaded.

**Relative level** compares your ally’s contributions with yours on a scale of 1 to 5. A 3 means about the same as you. AI-generated, for reference only. It compares past contributions with yours and is not a rating of the player.

The estimate and confidence appear after one game together with comparable data. The number in parentheses counts games with usable data. Fewer games mean lower confidence, and short games count less toward confidence. Without comparable data, no estimate is shown. The level, confidence and game count stay on this device and are never uploaded. To hide them, turn off **Show relative level** under **Settings → Overlay**.

If the app missed one of your accounts, expand the name in **Players** and check all the accounts listed before choosing **Mark as my account**. This marks every account listed under that name as yours, including for any uploads you enable. Games between your own accounts are excluded from ally statistics. Resetting settings keeps these marks. You can remove them in the same place.

## Statistics

Under **Statistics → My performance**, compare your kill share and effective APM for each commander with results from allies who used the same commander. This table uses the same local games as the ally card, ignores the filters above it and is never uploaded.

## Error reports

Off by default. With **Send error reports automatically** ticked in **Settings → General**, the app sends this to `https://api.cxlcoop.com` when something fails: the kind and reason of the error, the place in the code, how often it happened, the app version, interface language, Windows version and a random number used only to limit repeats. The service keeps the country or region, not the IP address. File paths, replay names, accounts, the Windows user name and player names are removed first. The same error is sent once a day at most, five kinds a day, never during a match, and is kept for 30 days.

Without the option, only pressing **Send error report** on the startup error screen sends that one error.

## Update check

By default, the app checks for a new version at startup and reuses a successful result for 24 hours. It asks GitHub only for the latest release number and sends no personal or device information, though GitHub can see your IP address just as it can when you visit a web page. Turn off **Check for new versions at startup** in **Settings → General**, or use **Check now** at any time. You can also press **Check for updates** at the lower left. When there is a new version, that button turns into an orange **New version** button and a notice pops up at the lower right; either one opens the download page in your browser, and nothing downloads automatically. A version you closed with **Later** does not pop up at startup again, but its button stays.

## Feedback

The **Feedback** page in the sidebar sends a message to the author. Pick a type and the area it is about, write your message, and optionally leave a way to reply.

You can add up to three screenshots: choose picture files, or press Ctrl+V on the page to paste one (Win+Shift+S captures part of the screen). The app makes each picture smaller on your PC first (longest side 1920 px, at most 300 KB) and sends only that copy. A screenshot reaches the author exactly as it looks, so check that it shows nothing you would rather keep to yourself.

Nothing is sent until you press **Send**. Each message goes to `https://api.cxlcoop.com` with the app version, the interface language and a random number used only to limit repeat submissions. This number is not the upload installation ID. With **Attach device details** ticked, the message also carries your Windows and WebView2 versions, screen resolution and scaling, computer model, processor, graphics card and memory size. Open **See what is attached** to read them first. Replay files, logs, player names and account IDs are never attached. The service records a country or region code and does not store your IP address.

If the service cannot take a message right away, for example when you are offline, the app keeps it in `feedback_outbox.json` in its data folder and sends it later by itself. It holds up to 20 messages, each for at most 14 days.

Feedback works whether or not data upload is on. The service accepts up to 10 messages a day from one copy of the app; anything beyond that waits in the outbox. Because a message is not linked to an installation, **Stop uploading and delete my data** does not remove it. To have one removed, write to the author through the same page and quote it.

## Data upload

**Both options are off by default.** On first launch, including after upgrading from a version without these options, the app asks once. You can choose either, both or neither. Closing the prompt or pressing Esc leaves both off. You can use the analyzer without sharing data.

The [update check](#update-check) runs independently of these choices. So does [feedback](#feedback), which is sent only when you press Send.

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

The app sends eligible history, including archived entries, in batches of up to 50 summaries. It then sends new games and can resend a summary after analysis adds details. When a release adds fields, older games that still have full analysis data on your PC are sent once more from that data, without analyzing replays again. Only official co-op games with both commanders and both account IDs qualify. Custom maps, `[MM]` maps, spectator recordings and non-co-op games are excluded.

- A replay fingerprint for deduplication, local match time and UTC offset, region, game version, map, result, duration, difficulty, Brutal+ tier, weekly or custom mutation details, mutators, enemy race and army composition.
- When available, a match fingerprint that links different recordings of the same game. It is calculated from lobby data and opening commands and contains no file contents.
- Each player’s slot, account ID, name, whether the account is local, commander, level, prestige, mastery points, APM and kills.
- Analysis status and, where available, bonus objectives, effective APM, redundant action rate, worker count at six minutes and expansion timing.
- For fully analyzed games, each player’s objective counts (shuttles, void rifts, propagators and other map or mutator targets, as numbers only), army value at eight minutes, the number and longest length of pauses over one minute without input, and the time a player left early. The leave time is a number of seconds and contains no chat.

### Privacy and controls

Uploads go to `https://api.cxlcoop.com` on Cloudflare over HTTPS and pause during loading and play. The service records a country or region code and does not store your IP address. Uploads exclude replay files, chat, player notes, file paths, Windows usernames, computer names, hardware serial numbers, MAC addresses, Twitch or AOM accounts and keys, and actual hotkey combinations.

The first time you opt in, the app generates a random installation ID and key. Both upload types include the app version, send time, installation ID and key. Deletion requests also use the ID and key. Keep `Settings.json` private. The server stores only a hash of the key.

You can manage uploads under **Settings → General → Data upload**.

- Choose **Preview data** even before opting in. It shows the device data, the number of pending match records and one sample if available. The key is masked.
- Turn off either category to stop sending it and clear its pending uploads. Previously uploaded data stays on the server. Resetting settings preserves your choices.
- Choose **Stop uploading and delete my data** and confirm. Both uploads stop immediately. If the service is unavailable, the app retries the deletion later. Once complete, the app clears the installation ID and key. Matches and accounts that other uploads still reference may remain.

## Changelog

### 2026.12.26.2

- Optional [error reports](#error-reports), off by default: when something fails, the reason and the place in the code go to the author. File paths, replay names, accounts and player names are removed first.
- The startup error screen has a **Send error report** button that sends that one error, and long paths there no longer run off the page.

### 2026.12.26

- Fixed "Sidecar error: invalid load key" and an empty Games page. A power cut or crash could leave the game cache full of zero bytes, and the app then never got past it. The cache is now written safely, a copy is kept, and a damaged file is set aside and rebuilt.
- Brutal+ first games on the Americas, Europe and Asia servers show their mutators again. These servers use a different data package from China since build 95841, and only China's was on the list. Games shown as "Not recorded" are read again in the background.
- Logs are in the `logs` folder next to the EXE, with times and the full reason of an error. **Open log folder** in **Settings → General** and on the Links page opens it.
- The Games page can be filtered by server region.
- The version and links at the lower left are easier to see, with a **Check for updates** button. A new version shows as an orange button and a notice.

### 2026.12.25

- Rows on the **Players** page have an **Ally info** button. Expand a player and press it to see the same ally card as on the Games page.
- The button appears for players who have a card. The card counts Brutal, Brutal+ and mutation games only; a player met only in other games gets a short note instead.

### 2026.12.24

- The app no longer reports the WebView2 runtime as missing on PCs where the Windows tool `reg.exe` is blocked. It now asks WebView2 directly.
- When WebView2 really cannot be found, the prompt shows why, so a screenshot of it is enough to get help.
- A `WEBVIEW2_BROWSER_EXECUTABLE_FOLDER` setting that points to a folder that no longer exists is ignored instead of stopping the app from opening.

### 2026.12.23

- **Players** has one row per game account. A player who changed their name is one row again, with the earlier names listed underneath; two accounts that share a name are two rows.
- The **You** tag follows the account, not the name, so a partner is no longer tagged because of a name. An account this PC found by itself can now be taken out with **Not my account**, and put back with **Mark as my account**.
- **Feedback** accepts up to three screenshots, from files or pasted with Ctrl+V. They are made smaller on your PC before sending.

### 2026.12.22.4

- With the overlay set to Interactive, only the panels it shows take the mouse. The transparent rest no longer covers the windows underneath.
- The overlay shows EPM (effective actions per minute) next to each player's APM.
- The charts on the left of the overlay line up with the top of the result panel on the right.
- New quick start. It appears once on first use, after the language and data upload questions, and explains the default hotkey (`Ctrl+\`), how to show and hide the overlay yourself, and where to change the hotkeys. You can open it again under Settings → Hotkeys.

### 2026.12.22.3

- With **Match records** upload on, each game now also includes both players’ objective counts, army value at eight minutes, pauses without input and the time a player left early. Fully analyzed games you already uploaded are sent once more in the background, after new games and never during play, so the pending count rises for a while. Nothing changes if upload is off. **Preview data** shows the new fields before anything is sent.

### 2026.12.22.2

- New **Feedback** page. Choose a type and an area, write a message and send it straight to the author. Device details are optional and shown before sending. Messages that cannot be delivered right away are kept and sent later automatically.

### 2026.12.22

The lower left now shows a link when a newer release is available. You can check manually or turn off startup checks in **Settings → General**.

- English is now the default language. On first launch, you can choose English or Simplified Chinese.
- The README now lists what changed from the original SCO.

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

- Licensed under the **GNU General Public License v3.0** (see `LICENSE`). Complete corresponding source code: https://github.com/cxl99999/CXLCoopAnalyzer (tag `v2026.12.26.2` for this release).
- Forked from **Maguro's StarCraft II Coop Overlay (SCO) v2.48**: https://github.com/FluffyMaguro/SC2_Coop_Overlay
- Brutal+ replay seed reconstruction algorithm provided by **bbx**.
- Full third-party notices in `THIRD_PARTY_NOTICES.txt`.
