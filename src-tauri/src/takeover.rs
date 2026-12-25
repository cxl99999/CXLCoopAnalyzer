//! First-launch verified v35 data directory takeover backup (pure-Rust SHA-256, zero external crates)
//! and Microsoft Edge WebView2 Runtime availability check with friendly prompt.

use serde_json::{json, Value};
use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};

pub const TAKEOVER_MARKER_NAME: &str = ".cxl_v2_takeover.json";
pub const APP_VERSION_DISPLAY: &str = "2026.12.26.2";
pub const WEBVIEW2_DOWNLOAD_URL: &str = "https://developer.microsoft.com/microsoft-edge/webview2/";

// ---------------------------------------------------------------------------
// Minimal FIPS 180-4 SHA-256 (zero external crates, offline-safe)
// ---------------------------------------------------------------------------
const K256: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

struct Sha256 {
    h: [u32; 8],
    buf: [u8; 64],
    buf_len: usize,
    total_bits: u64,
}

impl Sha256 {
    fn new() -> Self {
        Self {
            h: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
            ],
            buf: [0u8; 64],
            buf_len: 0,
            total_bits: 0,
        }
    }

    fn compress(h: &mut [u32; 8], block: &[u8; 64]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                block[i * 4],
                block[i * 4 + 1],
                block[i * 4 + 2],
                block[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = *h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(K256[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);

            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }

    fn update(&mut self, mut data: &[u8]) {
        self.total_bits = self.total_bits.wrapping_add((data.len() as u64) * 8);
        if self.buf_len > 0 {
            let take = (64 - self.buf_len).min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                let blk = self.buf;
                Self::compress(&mut self.h, &blk);
                self.buf_len = 0;
            }
        }
        while data.len() >= 64 {
            let mut blk = [0u8; 64];
            blk.copy_from_slice(&data[..64]);
            Self::compress(&mut self.h, &blk);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }

    fn finalize_hex(mut self) -> String {
        let total_bits = self.total_bits;
        self.buf[self.buf_len] = 0x80;
        self.buf_len += 1;
        if self.buf_len > 56 {
            for b in &mut self.buf[self.buf_len..64] {
                *b = 0;
            }
            let blk = self.buf;
            Self::compress(&mut self.h, &blk);
            self.buf = [0u8; 64];
            self.buf_len = 0;
        }
        for b in &mut self.buf[self.buf_len..56] {
            *b = 0;
        }
        self.buf[56..64].copy_from_slice(&total_bits.to_be_bytes());
        let blk = self.buf;
        Self::compress(&mut self.h, &blk);

        let mut out = String::with_capacity(64);
        for word in self.h {
            use std::fmt::Write;
            let _ = write!(out, "{word:08X}");
        }
        out
    }
}

pub fn sha256_file(path: &Path) -> Result<(String, u64), String> {
    let mut file = File::open(path).map_err(|e| format!("open {} failed: {e}", path.display()))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65536];
    let mut total = 0u64;
    loop {
        let n = file.read(&mut buf).map_err(|e| format!("read {} failed: {e}", path.display()))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
        total += n as u64;
    }
    Ok((hasher.finalize_hex(), total))
}

#[cfg(windows)]
fn local_timestamp_ymd_hms() -> String {
    #[repr(C)]
    struct SystemTimeWin {
        year: u16,
        month: u16,
        day_of_week: u16,
        day: u16,
        hour: u16,
        minute: u16,
        second: u16,
        milliseconds: u16,
    }
    extern "system" {
        fn GetLocalTime(lp_system_time: *mut SystemTimeWin);
    }
    let mut st = SystemTimeWin {
        year: 0, month: 0, day_of_week: 0, day: 0, hour: 0, minute: 0, second: 0, milliseconds: 0,
    };
    unsafe { GetLocalTime(&mut st); }
    format!(
        "{:04}{:02}{:02}_{:02}{:02}{:02}",
        st.year, st.month, st.day, st.hour, st.minute, st.second
    )
}

#[cfg(not(windows))]
fn local_timestamp_ymd_hms() -> String {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    format!("ts_{secs}")
}

fn collect_plain_files(root: &Path, cur: &Path, out: &mut Vec<PathBuf>) -> Result<(), String> {
    let entries = fs::read_dir(cur).map_err(|e| format!("read_dir {} failed: {e}", cur.display()))?;
    for entry in entries {
        let entry = entry.map_err(|e| format!("dir entry error: {e}"))?;
        let p = entry.path();
        let meta = fs::symlink_metadata(&p).map_err(|e| format!("stat {} failed: {e}", p.display()))?;
        if meta.file_type().is_symlink() {
            continue;
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
            if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
                continue;
            }
        }
        if meta.is_dir() {
            collect_plain_files(root, &p, out)?;
        } else if meta.is_file() {
            let rel = p.strip_prefix(root).map_err(|e| e.to_string())?.to_path_buf();
            out.push(rel);
        }
    }
    Ok(())
}

/// First-launch verified full backup of an existing v35 data directory before writing anything into it.
/// Writes `<data_dir>/.cxl_v2_takeover.json` ONLY after every single copied file matches SHA-256.
/// Subsequent launches see the marker and return immediately without backing up again.
pub fn ensure_v35_backup(data_dir: &Path) -> Result<Value, String> {
    let marker_path = data_dir.join(TAKEOVER_MARKER_NAME);
    if marker_path.is_file() {
        let existing = fs::read_to_string(&marker_path)
            .ok()
            .and_then(|s| serde_json::from_str::<Value>(&s).ok())
            .unwrap_or_else(|| json!({ "already_done": true }));
        return Ok(json!({
            "already_done": true,
            "marker": existing,
        }));
    }

    if !data_dir.is_dir() {
        fs::create_dir_all(data_dir)
            .map_err(|e| format!("create data dir {} failed: {e}", data_dir.display()))?;
        let marker = json!({
            "version": APP_VERSION_DISPLAY,
            "backed_up": false,
            "reason": "fresh_install",
            "timestamp": local_timestamp_ymd_hms(),
            "file_count": 0,
            "total_bytes": 0,
            "verified_sha256": true,
        });
        fs::write(&marker_path, serde_json::to_string_pretty(&marker).unwrap_or_default() + "\n")
            .map_err(|e| format!("write takeover marker failed: {e}"))?;
        return Ok(json!({ "already_done": false, "marker": marker }));
    }

    let mut rel_files: Vec<PathBuf> = Vec::new();
    collect_plain_files(data_dir, data_dir, &mut rel_files)?;
    rel_files.sort();

    if rel_files.is_empty() {
        let marker = json!({
            "version": APP_VERSION_DISPLAY,
            "backed_up": false,
            "reason": "empty_existing_dir",
            "timestamp": local_timestamp_ymd_hms(),
            "file_count": 0,
            "total_bytes": 0,
            "verified_sha256": true,
        });
        fs::write(&marker_path, serde_json::to_string_pretty(&marker).unwrap_or_default() + "\n")
            .map_err(|e| format!("write takeover marker failed: {e}"))?;
        return Ok(json!({ "already_done": false, "marker": marker }));
    }

    let ts = local_timestamp_ymd_hms();
    let parent = data_dir.parent().ok_or("data_dir has no parent directory")?;
    let base_name = data_dir
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("CXLCoopAnalyzer");
    let mut backup_dir = parent.join(format!("{base_name}.v35_backup_{ts}"));
    let mut suffix = 2u32;
    while backup_dir.exists() {
        backup_dir = parent.join(format!("{base_name}.v35_backup_{ts}_{suffix}"));
        suffix += 1;
    }

    fs::create_dir_all(&backup_dir)
        .map_err(|e| format!("create backup dir {} failed: {e}", backup_dir.display()))?;

    let mut total_bytes = 0u64;
    let mut verified_count = 0usize;

    for rel in &rel_files {
        let src = data_dir.join(rel);
        let dst = backup_dir.join(rel);
        if let Some(p) = dst.parent() {
            fs::create_dir_all(p)
                .map_err(|e| format!("mkdir {} failed: {e}", p.display()))?;
        }
        fs::copy(&src, &dst)
            .map_err(|e| format!("backup copy {} -> {} failed: {e}", src.display(), dst.display()))?;

        let (src_sha, src_len) = sha256_file(&src)?;
        let (dst_sha, dst_len) = sha256_file(&dst)?;
        if src_sha != dst_sha || src_len != dst_len {
            return Err(format!(
                "Backup SHA-256 verification FAILED for {}: src=({src_len}B {src_sha}) dst=({dst_len}B {dst_sha})",
                rel.display()
            ));
        }
        total_bytes += src_len;
        verified_count += 1;
    }

    // Double-check backup directory file count matches source file count 1:1
    let mut bk_files: Vec<PathBuf> = Vec::new();
    collect_plain_files(&backup_dir, &backup_dir, &mut bk_files)?;
    if bk_files.len() != rel_files.len() {
        return Err(format!(
            "Backup file count mismatch: expected {}, got {}",
            rel_files.len(),
            bk_files.len()
        ));
    }

    let marker = json!({
        "version": APP_VERSION_DISPLAY,
        "backed_up": true,
        "backup_dir": backup_dir.display().to_string(),
        "timestamp": ts,
        "file_count": verified_count,
        "total_bytes": total_bytes,
        "verified_sha256": true,
    });
    fs::write(&marker_path, serde_json::to_string_pretty(&marker).unwrap_or_default() + "\n")
        .map_err(|e| format!("write takeover marker failed: {e}"))?;

    Ok(json!({ "already_done": false, "marker": marker }))
}

// ---------------------------------------------------------------------------
// Microsoft Edge WebView2 Runtime detection & friendly prompt
// ---------------------------------------------------------------------------
const WEBVIEW2_FIXED_ENV: &str = "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER";

/// Looks for the WebView2 Runtime. Returns its version and which lookup found it
/// ("fixed", "loader" or "registry"), or why it was not found.
#[cfg(windows)]
pub fn probe_webview2_runtime() -> Result<(String, &'static str), String> {
    let test = |key: &str| std::env::var(key).ok().as_deref() == Some("1");
    if test("CXL_TEST_SIMULATE_NO_WEBVIEW2") {
        return Err("simulated".into());
    }
    let mut why: Vec<String> = Vec::new();
    if let Ok(fixed) = std::env::var(WEBVIEW2_FIXED_ENV) {
        let trimmed = fixed.trim();
        if !trimmed.is_empty() {
            if Path::new(trimmed).is_dir() {
                return Ok((format!("fixed:{trimmed}"), "fixed"));
            }
            // The runtime updates itself and removes old version folders. WebView2 would
            // fail on a folder that is gone, so drop it for this process only.
            std::env::remove_var(WEBVIEW2_FIXED_ENV);
            why.push("fixed folder missing".into());
        }
    }

    // Ask the WebView2 loader: it is the lookup the window itself will use.
    // Until 2026.12.23 only reg.exe was asked, which fails on PCs where it is blocked.
    if test("CXL_TEST_WEBVIEW2_NO_LOADER") {
        why.push("loader: skipped".into());
    } else {
        match tauri::webview_version() {
            Ok(ver) if !ver.trim().is_empty() && ver.trim() != "0.0.0.0" => {
                return Ok((ver.trim().to_string(), "loader"));
            }
            Ok(_) => why.push("loader: no version".into()),
            Err(e) => why.push(format!("loader: {e}")),
        }
    }

    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x08000000;
    let keys = [
        r"HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        r"HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        r"HKCU\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    ];
    for (n, key) in keys.iter().enumerate() {
        let out = match std::process::Command::new("reg.exe")
            .args(["query", key, "/v", "pv"])
            .creation_flags(CREATE_NO_WINDOW)
            .output()
        {
            Ok(out) => out,
            Err(e) => {
                why.push(format!("reg{}: {e}", n + 1));
                continue;
            }
        };
        if !out.status.success() {
            why.push(format!("reg{}: exit {}", n + 1, out.status.code().unwrap_or(-1)));
            continue;
        }
        let text = String::from_utf8_lossy(&out.stdout);
        for line in text.lines() {
            let trimmed = line.trim();
            if trimmed.to_ascii_lowercase().starts_with("pv") {
                if let Some(ver) = trimmed.split_whitespace().last() {
                    if !ver.is_empty() && ver != "0.0.0.0" {
                        return Ok((ver.to_string(), "registry"));
                    }
                }
            }
        }
        why.push(format!("reg{}: no pv", n + 1));
    }
    Err(why.join("; "))
}

#[cfg(not(windows))]
pub fn probe_webview2_runtime() -> Result<(String, &'static str), String> {
    Ok(("non-windows".to_string(), "none"))
}

pub fn webview2_missing_message(details: &str) -> String {
    let details: String = details.chars().take(300).collect();
    format!(
        "未检测到 Microsoft Edge WebView2 运行时（部分旧版 Windows 10 未预装）。\n\
         请先安装微软官方 WebView2 Runtime（常青独立安装程序），然后重新启动 CXL Coop Analyzer。\n\
         如果已经安装仍看到此提示，请把这个窗口截图发给作者。\n\n\
         Microsoft Edge WebView2 Runtime was not detected on this system.\n\
         Please install the official Evergreen WebView2 Runtime and restart CXL Coop Analyzer.\n\
         If it is installed and you still see this, send a screenshot of this window to the author.\n\n\
         点击“确定”打开官方下载页 / Click OK to open the official download page:\n\
         {WEBVIEW2_DOWNLOAD_URL}\n\n\
         检测详情 / Details: {details}"
    )
}

#[cfg(windows)]
pub fn show_error_dialog_and_maybe_open_url(title: &str, body: &str, open_url_on_ok: Option<&str>) {
    use windows::core::PCWSTR;
    use windows::Win32::UI::WindowsAndMessaging::{
        MessageBoxW, IDOK, MB_ICONERROR, MB_ICONWARNING, MB_OK, MB_OKCANCEL,
    };
    let to_w = |s: &str| -> Vec<u16> { s.encode_utf16().chain(std::iter::once(0)).collect() };
    let wt = to_w(title);
    let wb = to_w(body);
    let flags = if open_url_on_ok.is_some() {
        MB_OKCANCEL | MB_ICONWARNING
    } else {
        MB_OK | MB_ICONERROR
    };
    let ret = unsafe { MessageBoxW(None, PCWSTR(wb.as_ptr()), PCWSTR(wt.as_ptr()), flags) };
    if ret == IDOK {
        if let Some(url) = open_url_on_ok {
            let _ = crate::sidecar::open_url_external(url);
        }
    }
}

#[cfg(not(windows))]
pub fn show_error_dialog_and_maybe_open_url(_title: &str, body: &str, _open_url_on_ok: Option<&str>) {
    eprintln!("{body}");
}
