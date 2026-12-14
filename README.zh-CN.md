[English](README.md) | **简体中文**

# CXL Coop Analyzer

星际争霸 II 合作任务录像分析与游戏内结算叠加层工具。基于 Maguro 的 SCO v2.48，采用 GPL-3.0 协议开源；残酷+ 随机种子复算算法由 bbx 提供。

当前版本：**2026.12.14**

## 快速开始

1. **解压即用**：把发布包解压到**任意目录**（支持中文、日文和带空格的路径，不用安装），双击 `CXLCoopAnalyzer.exe` 运行。不要把 exe 单独拖出文件夹，同目录的 `sidecar\` 和 `sidecar_runtime\` 要一起保留。
2. **首次启动自动备份旧版数据**：
   - 数据目录是 `%LOCALAPPDATA%\CXLCoopAnalyzer\`，保存录像缓存、因子证据、玩家备注和设置。
   - 本机已有旧版（v35）数据时，**首次启动会把它完整复制到同级目录** `CXLCoopAnalyzer.v35_backup_YYYYMMDD_HHMMSS\`，逐个文件校验 SHA-256 通过后才开始使用；备份只做一次。
   - 需要开机自启时，在「设置 → 常规」勾选「随 Windows 启动」，程序会指向新版 EXE 并停用旧版的自启项。
3. **叠加层与热键**：
   - 对局结束生成新录像后会自动弹出结算叠加层；也可以在对局列表选中任意一局，点右下角「显示叠加层」。
   - 默认的显示/隐藏热键是 **`Ctrl+\`**，6 个热键都可以在「设置 → 热键」里改。
   - 叠加层会自动适配 1080p / 2K / 4K 和 Windows 显示缩放，也可以在「设置 → 叠加层 → 叠加层大小」里在 `70%–200%` 之间调。
4. **Windows 10 运行环境（WebView2 Runtime）**：
   - Windows 11 和更新过的 Windows 10 已自带 Microsoft Edge WebView2 运行时，发布包里不附带安装程序。
   - 旧版 Windows 10 没有装的话，启动时会弹出提示，可直接打开微软官方下载页：`https://developer.microsoft.com/microsoft-edge/webview2/`
5. **闪退或出错时发日志**：
   - 打开数据目录 `%LOCALAPPDATA%\CXLCoopAnalyzer\`（或在程序里「链接 → 诊断日志」），把下面这些文件发给作者（发之前可以先看一下有没有个人信息）：
     - `Logs.txt`
     - `sidecar_stderr.log`
     - `sidecar_crash.log`（如有）
     - `crash_trace.txt`（如有）

## 更新说明

### 2026.12.14

- 「设置 → 叠加层」新增「在叠加层隐藏精通」，默认关闭。开启后，当前叠加层立即隐藏双方的精通名称和点数，截图也同步生效。重启后保留选择，对局详情和统计页照常显示精通。

### 2026.12.09.3

- **不再生成空文件夹 `%LOCALAPPDATA%\com.cxlcoop.analyzer`**：窗口的网页数据统一放在 `%LOCALAPPDATA%\CXLCoopAnalyzer\webview2`。旧版留下的这个空文件夹可以直接删除。
- **源码改为放在 GitHub**：发布包不再附带 `source.zip`，源码就在本仓库，每个版本有同名 tag（如 `v2026.12.09.3`）。

### 2026.12.09.2

- **自动补全击杀数据**：后台用一个低优先级进程补全缺失的击杀占比，最新的局优先；打游戏时自动暂停，点哪局哪局先补，补完后列表、右侧详情和叠加层原地刷新。可在「设置 → 常规 → 自动补全击杀数据」开关。没有本地录像或两边击杀都为 0 的局显示 `—`，鼠标悬停会说明原因。
- **叠加层渐入渐出**：热键、按钮、赛后自动弹出、自动隐藏都统一为 `1000 ms` 渐入、`500 ms` 渐出；动画途中再切换会平滑反向；叠加层截图截到的是完全不透明的画面；鼠标穿透不受影响。

## 协议与致谢

- 采用 **GNU General Public License v3.0** 协议（见 `LICENSE`）。完整源码：https://github.com/cxl99999/CXLCoopAnalyzer ，本版本对应 tag `v2026.12.14`。
- 基于 **Maguro 的 StarCraft II Coop Overlay (SCO) v2.48**：https://github.com/FluffyMaguro/SC2_Coop_Overlay
- 残酷+ 录像随机种子复算算法由 **bbx** 提供。
- 第三方组件声明见 `THIRD_PARTY_NOTICES.txt`。
