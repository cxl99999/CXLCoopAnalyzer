# CXL Coop Analyzer (2026.12.09.3)

星际争霸 II 合作任务录像分析与游戏内结算叠加层工具（基于 Maguro 的 SCO v2.48，采用 GPL-3.0 协议开源；残酷+ 随机种子复算算法由 bbx 提供）。

StarCraft II Co-op Missions replay analyzer and in-game post-match overlay (Forked from Maguro's SCO v2.48, GPL-3.0; Brutal+ seed reconstruction algorithm provided by bbx).

### 2026.12.09.3 更新说明 / Changelog

- **不再生成空文件夹 `%LOCALAPPDATA%\com.cxlcoop.analyzer`**：窗口的网页数据统一放在 `%LOCALAPPDATA%\CXLCoopAnalyzer\webview2`。旧版留下的这个空文件夹可以直接删除。
- **源码改为放在 GitHub**：发布包不再附带 `source.zip`，源码见 https://github.com/cxl99999/CXLCoopAnalyzer（每个版本对应同名 tag，如 `v2026.12.09.3`）。
- **No more empty `%LOCALAPPDATA%\com.cxlcoop.analyzer` folder**: all WebView2 data lives in `%LOCALAPPDATA%\CXLCoopAnalyzer\webview2`. The empty folder left by earlier versions can be deleted.
- **Source code on GitHub**: the release no longer bundles `source.zip`; see https://github.com/cxl99999/CXLCoopAnalyzer (each release has a matching tag, e.g. `v2026.12.09.3`).

### 2026.12.09.2 更新说明 / Changelog

- **自动补全击杀数据**：启动后在后台低优先级单进程中按最新对局优先自动补全缺失的击杀占比，选中某局时优先解析并原位实时刷新列表/右侧详情/叠加层；对局进行中自动暂停补全；支持在「设置 → 常规 → 自动补全击杀数据」开关。对缺少本地录像或 0 击杀对局显示 `—` 及中英悬停提示（不再误显 `0% / 0%`）。
- **叠加层平滑渐入渐出**：所有显示/隐藏路径（热键、按钮、赛后自动弹出与定时自动隐藏）统一采用 `1000ms ease-out` 渐入、`500ms ease-in` 渐出；渐出结束后再隐藏窗口，连续快速切换平滑反向过渡无闪烁；截图自动锁定完全不透明帧，鼠标穿透不受影响。
- **Auto Kill-Share Backfill**: Low-priority background worker backfills missing kill shares newest-first (pausing during active SC2 matches, prioritizing clicked games, and updating rows/detail/overlay in-place); toggleable in **Settings → General → Auto-fill kill data**.
- **Smooth Overlay Transitions**: Unified `1000ms ease-out` fade-in and `500ms ease-in` fade-out across all trigger paths, seamless mid-fade reversal with zero flicker, and opaque-frame capture for screenshots.

---

## 快速开始（中文）

1. **绿色解压即用**：将压缩包解压到**任意目录**（支持中文、日文及含空格路径，无需安装），双击 `CXLCoopAnalyzer.exe` 即可运行。请勿将单独的 exe 拖出文件夹，需保留同目录的 `sidecar\` 与 `sidecar_runtime\`。
2. **首次启动自动备份旧版数据**：
   - 数据目录沿用 `%LOCALAPPDATA%\CXLCoopAnalyzer\`（保存录像缓存、因子证据、玩家备注与设置）。
   - 如果本机已有旧版（v35）数据，**首次启动时会自动完整复制到同级目录** `CXLCoopAnalyzer.v35_backup_YYYYMMDD_HHMMSS\`，并逐文件校验 SHA-256 通过后才开始使用；备份仅执行一次。
   - 如需沿用开机自启，在「设置 → 常规」中勾选「随 Windows 启动」，程序会自动指向新版 EXE 并停用旧版自启项。
3. **叠加层与热键**：
   - 对局结束生成新录像后自动弹出结算叠加层；也可在对局列表选中任意一局后点击右下角「显示叠加层」查看。
   - 默认全局显示/隐藏热键为 **`Ctrl+\`**（可在「设置 → 热键」自定义全部 6 项热键）。
   - 叠加层会自动适配 1080p / 2K / 4K 及 Windows DPI 缩放，也可在「设置 → 叠加层 → 叠加层大小」中于 `70%–200%` 自由调节。
4. **Windows 10 运行环境说明（WebView2 Runtime）**：
   - Windows 11 及更新后的 Windows 10 已内置 Microsoft Edge WebView2 运行时；本发布包**未内置** WebView2 安装程序以保持体积精简。
   - 若旧版 Windows 10 尚未安装，启动时会弹出明确提示并可直接打开微软官方下载页：
     `https://developer.microsoft.com/microsoft-edge/webview2/`
5. **遇到闪退或异常时反馈日志**：
   - 打开数据目录 `%LOCALAPPDATA%\CXLCoopAnalyzer\`（或在应用内「链接 → 诊断日志」点击复制），将以下日志文件发给作者即可（发送前可先确认不含个人隐私）：
     - `Logs.txt`
     - `sidecar_stderr.log`
     - `sidecar_crash.log`（如有）
     - `crash_trace.txt`（如有）

---

## Quick Start (English)

1. **Portable**: Extract the zip archive to **any folder** (Unicode and spaces supported) and run `CXLCoopAnalyzer.exe`. Keep `sidecar\` and `sidecar_runtime\` alongside the executable.
2. **First-Launch Verified Backup**:
   - Uses `%LOCALAPPDATA%\CXLCoopAnalyzer\` for replay cache, Brutal+ factor evidence, player notes, and settings.
   - If legacy v35 data exists, the first launch creates a full sibling backup `CXLCoopAnalyzer.v35_backup_YYYYMMDD_HHMMSS\` and verifies every file's SHA-256 before writing anything. Backup runs once only.
3. **Overlay & Hotkeys**:
   - Post-game overlay pops up automatically after a match, or toggle manually from the Games tab.
   - Default Show/Hide global hotkey: **`Ctrl+\`** (customizable under **Settings → Hotkeys**).
   - Auto-scales across 1080p / 1440p / 4K and Windows DPI settings, with an independent **Overlay size** (`70%–200%`) slider in Settings.
4. **WebView2 Runtime (Older Windows 10)**:
   - Built into Windows 11 and updated Windows 10 (no bootstrapper bundled). If missing, startup displays a clear prompt linking to `https://developer.microsoft.com/microsoft-edge/webview2/`.
5. **Crash / Bug Logs**:
   - Located in `%LOCALAPPDATA%\CXLCoopAnalyzer\`: `Logs.txt`, `sidecar_stderr.log`, `sidecar_crash.log`, `crash_trace.txt` (also viewable via **Links → Debug window**).

---

## License & Credits

- Licensed under **GNU General Public License v3.0** (see `LICENSE`). Complete corresponding source code: https://github.com/cxl99999/CXLCoopAnalyzer (tag `v2026.12.09.3` for this release).
- 源码（GPL-3.0）：https://github.com/cxl99999/CXLCoopAnalyzer，本版本对应 tag `v2026.12.09.3`。
- Forked from **Maguro's StarCraft II Coop Overlay (SCO) v2.48**: `https://github.com/FluffyMaguro/SC2_Coop_Overlay`
- Brutal+ replay seed reconstruction algorithm provided by **bbx**.
- Full third-party notices in `THIRD_PARTY_NOTICES.txt`.
