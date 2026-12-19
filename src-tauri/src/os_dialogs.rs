//! Native Win32 folder/file pickers (IFileOpenDialog), Desktop path, Desktop shortcut,
//! and dev-scoped Windows startup registry toggle (zero external crates).

use std::path::{Path, PathBuf};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

#[cfg(windows)]
fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

#[cfg(windows)]
pub fn desktop_dir() -> PathBuf {
    use windows::Win32::UI::Shell::{SHGetFolderPathW, CSIDL_DESKTOPDIRECTORY};
    let mut buf = [0u16; 260];
    unsafe {
        if SHGetFolderPathW(None, CSIDL_DESKTOPDIRECTORY as i32, None, 0, &mut buf).is_ok() {
            let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
            let p = PathBuf::from(String::from_utf16_lossy(&buf[..len]));
            if p.is_dir() {
                return p;
            }
        }
    }
    if let Ok(profile) = std::env::var("USERPROFILE") {
        let candidate = PathBuf::from(profile).join("Desktop");
        if candidate.is_dir() {
            return candidate;
        }
    }
    crate::sidecar::dev_data_dir().join("screenshots")
}

#[cfg(not(windows))]
pub fn desktop_dir() -> PathBuf {
    crate::sidecar::dev_data_dir().join("screenshots")
}

#[cfg(windows)]
pub fn pick_folder(title: &str, initial_dir: Option<&str>) -> Result<Option<String>, String> {
    let title_owned = title.to_string();
    let init_owned = initial_dir.map(|s| s.to_string());
    // Run COM dialog on a dedicated STA thread so it never conflicts with WebView2's thread
    std::thread::spawn(move || pick_folder_sta(&title_owned, init_owned.as_deref()))
        .join()
        .map_err(|_| "Folder picker thread panicked".to_string())?
}

#[cfg(windows)]
fn pick_folder_sta(title: &str, initial_dir: Option<&str>) -> Result<Option<String>, String> {
    use windows::core::{PCWSTR, PWSTR};
    use windows::Win32::Foundation::ERROR_CANCELLED;
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED,
    };
    use windows::Win32::UI::Shell::{
        FileOpenDialog, IFileOpenDialog, IShellItem, SHCreateItemFromParsingName,
        FOS_FORCEFILESYSTEM, FOS_PATHMUSTEXIST, FOS_PICKFOLDERS, SIGDN_FILESYSPATH,
    };

    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let res = (|| -> Result<Option<String>, String> {
            let dlg: IFileOpenDialog =
                CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)
                    .map_err(|e| format!("FileOpenDialog create failed: {e}"))?;
            let opts = dlg.GetOptions().map_err(|e| e.to_string())?;
            dlg.SetOptions(opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST)
                .map_err(|e| e.to_string())?;
            let wtitle = to_wide(title);
            let _ = dlg.SetTitle(PCWSTR(wtitle.as_ptr()));
            if let Some(dir) = initial_dir {
                if Path::new(dir).is_dir() {
                    let wdir = to_wide(dir);
                    if let Ok(folder_item) =
                        SHCreateItemFromParsingName::<_, _, IShellItem>(PCWSTR(wdir.as_ptr()), None)
                    {
                        let _ = dlg.SetFolder(&folder_item);
                    }
                }
            }
            match dlg.Show(None) {
                Ok(()) => {}
                Err(e) if e.code() == ERROR_CANCELLED.to_hresult() => return Ok(None),
                Err(e) => return Err(format!("Dialog failed: {e}")),
            }
            let item = dlg.GetResult().map_err(|e| e.to_string())?;
            let raw: PWSTR = item.GetDisplayName(SIGDN_FILESYSPATH).map_err(|e| e.to_string())?;
            let out = raw.to_string().map_err(|e| e.to_string())?;
            CoTaskMemFree(Some(raw.0 as *const core::ffi::c_void));
            Ok(Some(out))
        })();
        CoUninitialize();
        res
    }
}

#[cfg(windows)]
pub fn pick_replay_file(title: &str, initial_dir: Option<&str>) -> Result<Option<String>, String> {
    let title_owned = title.to_string();
    let init_owned = initial_dir.map(|s| s.to_string());
    std::thread::spawn(move || pick_replay_file_sta(&title_owned, init_owned.as_deref()))
        .join()
        .map_err(|_| "File picker thread panicked".to_string())?
}

#[cfg(windows)]
fn pick_replay_file_sta(title: &str, initial_dir: Option<&str>) -> Result<Option<String>, String> {
    use windows::core::{PCWSTR, PWSTR};
    use windows::Win32::Foundation::ERROR_CANCELLED;
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED,
    };
    use windows::Win32::UI::Shell::Common::COMDLG_FILTERSPEC;
    use windows::Win32::UI::Shell::{
        FileOpenDialog, IFileOpenDialog, IShellItem, SHCreateItemFromParsingName,
        FOS_FILEMUSTEXIST, FOS_FORCEFILESYSTEM, SIGDN_FILESYSPATH,
    };

    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let res = (|| -> Result<Option<String>, String> {
            let dlg: IFileOpenDialog =
                CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER)
                    .map_err(|e| format!("FileOpenDialog create failed: {e}"))?;
            let opts = dlg.GetOptions().map_err(|e| e.to_string())?;
            dlg.SetOptions(opts | FOS_FILEMUSTEXIST | FOS_FORCEFILESYSTEM)
                .map_err(|e| e.to_string())?;
            let wtitle = to_wide(title);
            let _ = dlg.SetTitle(PCWSTR(wtitle.as_ptr()));
            let name1 = to_wide("SC2 Replay (*.SC2Replay)");
            let spec1 = to_wide("*.SC2Replay");
            let name2 = to_wide("All files (*.*)");
            let spec2 = to_wide("*.*");
            let filters = [
                COMDLG_FILTERSPEC {
                    pszName: PCWSTR(name1.as_ptr()),
                    pszSpec: PCWSTR(spec1.as_ptr()),
                },
                COMDLG_FILTERSPEC {
                    pszName: PCWSTR(name2.as_ptr()),
                    pszSpec: PCWSTR(spec2.as_ptr()),
                },
            ];
            let _ = dlg.SetFileTypes(&filters);
            if let Some(dir) = initial_dir {
                if Path::new(dir).is_dir() {
                    let wdir = to_wide(dir);
                    if let Ok(folder_item) =
                        SHCreateItemFromParsingName::<_, _, IShellItem>(PCWSTR(wdir.as_ptr()), None)
                    {
                        let _ = dlg.SetFolder(&folder_item);
                    }
                }
            }
            match dlg.Show(None) {
                Ok(()) => {}
                Err(e) if e.code() == ERROR_CANCELLED.to_hresult() => return Ok(None),
                Err(e) => return Err(format!("Dialog failed: {e}")),
            }
            let item = dlg.GetResult().map_err(|e| e.to_string())?;
            let raw: PWSTR = item.GetDisplayName(SIGDN_FILESYSPATH).map_err(|e| e.to_string())?;
            let out = raw.to_string().map_err(|e| e.to_string())?;
            CoTaskMemFree(Some(raw.0 as *const core::ffi::c_void));
            Ok(Some(out))
        })();
        CoUninitialize();
        res
    }
}

/// Create a desktop shortcut (.url pointing to the current CXLCoopAnalyzer.exe).
/// Accepts optional `dest_dir` for isolated testing.
pub fn create_desktop_shortcut(dest_dir: Option<&Path>) -> Result<String, String> {
    let exe = std::env::current_exe().map_err(|e| format!("current_exe failed: {e}"))?;
    let target_dir = dest_dir.map(|p| p.to_path_buf()).unwrap_or_else(desktop_dir);
    std::fs::create_dir_all(&target_dir).map_err(|e| format!("mkdir failed: {e}"))?;
    let shortcut_path = target_dir.join("CXL Coop Analyzer.url");
    let exe_str = exe.display().to_string();
    let url_path = exe_str.replace('\\', "/");
    let content = format!(
        "[InternetShortcut]\r\nURL=file:///{url_path}\r\nIconFile={exe_str}\r\nIconIndex=0\r\n"
    );
    // Windows INI readers treat narrow files as the system ANSI code page.
    let bytes: Vec<u8> = std::iter::once(0xfeffu16).chain(content.encode_utf16())
        .flat_map(u16::to_le_bytes).collect();
    std::fs::write(&shortcut_path, bytes).map_err(|e| format!("write shortcut failed: {e}"))?;
    Ok(shortcut_path.display().to_string())
}

#[cfg(windows)]
fn startup_folder_dir() -> Option<PathBuf> {
    if let Ok(ov) = std::env::var("CXL_STARTUP_FOLDER_DIR") {
        let trimmed = ov.trim();
        if !trimmed.is_empty() {
            return Some(PathBuf::from(trimmed));
        }
    }
    use windows::Win32::UI::Shell::{SHGetFolderPathW, CSIDL_STARTUP};
    let mut buf = [0u16; 260];
    unsafe {
        if SHGetFolderPathW(None, CSIDL_STARTUP as i32, None, 0, &mut buf).is_ok() {
            let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
            let p = PathBuf::from(String::from_utf16_lossy(&buf[..len]));
            if !p.as_os_str().is_empty() {
                return Some(p);
            }
        }
    }
    None
}

#[cfg(windows)]
fn startup_reg_key() -> String {
    if let Ok(ov) = std::env::var("CXL_STARTUP_REG_KEY") {
        let trimmed = ov.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run".to_string()
}

#[cfg(windows)]
fn reg_value_exists(key: &str, value_name: &str) -> bool {
    std::process::Command::new("reg.exe")
        .creation_flags(CREATE_NO_WINDOW)
        .args(["query", key, "/v", value_name])
        .output()
        .map(|o| o.status.success())
        .unwrap_or(false)
}

#[cfg(windows)]
fn disable_legacy_startup_entries(reg_key: &str) -> Vec<String> {
    let mut disabled: Vec<String> = Vec::new();
    let archive_dir = crate::sidecar::app_data_dir().join("disabled_legacy_startup");

    // 1. v35 / upstream per-user Startup folder shortcuts (move to backup dir, never delete)
    if let Some(startup_dir) = startup_folder_dir() {
        let legacy_names = [
            "CXLCoopAnalyzer.url",
            "CXL Coop Analyzer.url",
            "CXLCoopAnalyzer.lnk",
            "CXL Coop Analyzer.lnk",
            "SCO.url",
            "StarCraft Co-op Overlay.lnk",
        ];
        for fname in legacy_names {
            let src = startup_dir.join(fname);
            if src.is_file() {
                if std::fs::create_dir_all(&archive_dir).is_ok() {
                    let mut dst = archive_dir.join(fname);
                    if dst.exists() {
                        let ts = std::time::SystemTime::now()
                            .duration_since(std::time::UNIX_EPOCH)
                            .map(|d| d.as_secs())
                            .unwrap_or(0);
                        dst = archive_dir.join(format!("{ts}_{fname}"));
                    }
                    if std::fs::rename(&src, &dst).is_ok() {
                        let entry = format!("startup_folder:{fname} -> {}", dst.display());
                        crate::sidecar::append_startup_log(&format!("autostart.disabled_legacy {entry}"));
                        disabled.push(entry);
                    }
                }
            }
        }
    }

    // 2. Upstream SCO / legacy HKCU Run registry values (never touches CXLCoopAnalyzerWV2Dev)
    for legacy_val in ["StarCraft Co-op Overlay", "CXL Coop Analyzer"] {
        if reg_value_exists(reg_key, legacy_val) {
            let ok = std::process::Command::new("reg.exe")
                .creation_flags(CREATE_NO_WINDOW)
                .args(["delete", reg_key, "/v", legacy_val, "/f"])
                .output()
                .map(|o| o.status.success())
                .unwrap_or(false);
            if ok {
                let entry = format!("registry:{reg_key}\\{legacy_val}");
                crate::sidecar::append_startup_log(&format!("autostart.disabled_legacy {entry}"));
                disabled.push(entry);
            }
        }
    }

    disabled
}

#[cfg(windows)]
fn startup_access_allowed() -> bool {
    if std::env::args().any(|a| matches!(a.as_str(), "--qa-rpc" | "--bench" | "--gate-c-rpc")) {
        return false;
    }
    std::env::var("CXL_ISOLATED_TEST").as_deref() != Ok("1")
        || ["CXL_STARTUP_REG_KEY", "CXL_STARTUP_FOLDER_DIR"].iter()
            .all(|k| !std::env::var(k).unwrap_or_default().trim().is_empty())
}

// Compare all four numeric components from the packaged executable, including
// the revision that Cargo's three-part version does not represent.
#[cfg(windows)]
fn file_version(path: &Path) -> Option<(u32, u32)> {
    use std::os::windows::ffi::OsStrExt;
    use windows::core::{w, PCWSTR};
    use windows::Win32::Storage::FileSystem::{
        GetFileVersionInfoSizeW, GetFileVersionInfoW, VerQueryValueW, VS_FFI_SIGNATURE, VS_FIXEDFILEINFO,
    };

    let wide: Vec<_> = path.as_os_str().encode_wide().chain(Some(0)).collect();
    let name = PCWSTR(wide.as_ptr());
    unsafe {
        let bytes = GetFileVersionInfoSizeW(name, None);
        if bytes == 0 {
            return None;
        }
        let mut buffer = vec![0u32; (bytes as usize).div_ceil(4)];
        GetFileVersionInfoW(name, None, bytes, buffer.as_mut_ptr().cast()).ok()?;
        let mut value = std::ptr::null_mut();
        let mut size = 0;
        if !VerQueryValueW(buffer.as_ptr().cast(), w!("\\"), &mut value, &mut size).as_bool()
            || value.is_null() || size < std::mem::size_of::<VS_FIXEDFILEINFO>() as u32
        {
            return None;
        }
        let info = value.cast::<VS_FIXEDFILEINFO>().read_unaligned();
        (info.dwSignature == VS_FFI_SIGNATURE as u32)
            .then_some((info.dwFileVersionMS, info.dwFileVersionLS))
    }
}

#[cfg(windows)]
fn startup_exe(command: &str) -> Option<&Path> {
    let command = command.trim();
    let exe = match command.strip_prefix('"') {
        Some(rest) => rest.split_once('"')?.0,
        None => command,
    };
    let path = Path::new(exe);
    (path.is_absolute() && path.extension()?.eq_ignore_ascii_case("exe")).then_some(path)
}

#[cfg(windows)]
fn should_refresh_startup(command: &str, exe: &Path) -> bool {
    let Some(old) = startup_exe(command) else { return false };
    if old == exe {
        return false;
    }
    // An inaccessible target or missing version resource is not evidence of
    // an upgrade. Preserve the existing choice in both cases.
    match old.try_exists() {
        Ok(false) => true,
        Ok(true) => file_version(old).zip(file_version(exe))
            .is_some_and(|(previous, current)| previous < current),
        Err(_) => false,
    }
}

/// Repair missing or older Run targets, leaving legacy entries untouched.
#[cfg(windows)]
pub fn refresh_startup_path() -> Result<(), String> {
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::{ERROR_FILE_NOT_FOUND, ERROR_SUCCESS};
    use windows::Win32::System::Registry::{RegGetValueW, HKEY_CURRENT_USER, RRF_RT_REG_SZ};
    if !startup_access_allowed() {
        return Ok(());
    }
    let key = startup_reg_key();
    let subkey = key.strip_prefix(r"HKCU\").or_else(|| key.strip_prefix(r"HKEY_CURRENT_USER\"))
        .ok_or("Expected an HKCU startup key")?;
    let subkey = to_wide(subkey);
    let name = to_wide("CXLCoopAnalyzer");
    let exe = std::env::current_exe().map_err(|e| format!("current_exe failed: {e}"))?;
    let quoted = format!("\"{}\"", exe.display());
    let mut old = vec![0u16; 32768];
    let mut size = (old.len() * 2) as u32;
    let status = unsafe {
        RegGetValueW(HKEY_CURRENT_USER, PCWSTR(subkey.as_ptr()), PCWSTR(name.as_ptr()), RRF_RT_REG_SZ,
            None, Some(old.as_mut_ptr().cast()), Some(&mut size))
    };
    if status == ERROR_SUCCESS {
        let command = String::from_utf16(&old[..size as usize / 2])
            .map_err(|_| "Invalid startup command encoding")?;
        if !should_refresh_startup(command.trim_end_matches('\0'), &exe) {
            return Ok(());
        }
    } else if status != ERROR_FILE_NOT_FOUND {
        return Err(format!("Failed to query startup entry: {status:?}"));
    }
    let output = std::process::Command::new("reg.exe").creation_flags(CREATE_NO_WINDOW)
        .args(["add", &key, "/v", "CXLCoopAnalyzer", "/t", "REG_SZ", "/d", &quoted, "/f"])
        .output().map_err(|e| format!("reg.exe failed: {e}"))?;
    if !output.status.success() {
        return Err("Could not update the startup path".to_string());
    }
    crate::sidecar::append_startup_log("autostart.path_refreshed");
    Ok(())
}

#[cfg(not(windows))]
pub fn refresh_startup_path() -> Result<(), String> {
    Ok(())
}

/// Configure HKCU Run startup entry for formal `CXLCoopAnalyzer`.
/// When enabled, also detects & disables legacy v35 (Startup folder) and upstream SCO (Run key) entries
/// and logs all changes. Supports `CXL_STARTUP_REG_KEY` and `CXL_STARTUP_FOLDER_DIR` for isolated QA testing.
#[cfg(windows)]
pub fn set_start_with_windows(enabled: bool) -> Result<(String, Vec<String>), String> {
    if !startup_access_allowed() {
        return Err("Windows startup changes are disabled in this test mode".to_string());
    }
    let exe = std::env::current_exe().map_err(|e| format!("current_exe failed: {e}"))?;
    let key = startup_reg_key();
    let value_name = "CXLCoopAnalyzer";
    let mut cmd = std::process::Command::new("reg.exe");
    cmd.creation_flags(CREATE_NO_WINDOW);
    if enabled {
        let quoted = format!("\"{}\"", exe.display());
        cmd.args(["add", &key, "/v", value_name, "/t", "REG_SZ", "/d", &quoted, "/f"]);
    } else {
        cmd.args(["delete", &key, "/v", value_name, "/f"]);
    }
    let output = cmd.output().map_err(|e| format!("reg.exe failed: {e}"))?;
    if !enabled {
        crate::sidecar::append_startup_log(&format!("autostart.disabled key={key}\\{value_name}"));
        return Ok(("disabled".to_string(), Vec::new()));
    }
    if output.status.success() {
        let disabled_legacy = disable_legacy_startup_entries(&key);
        crate::sidecar::append_startup_log(&format!(
            "autostart.enabled key={key}\\{value_name} target={} disabled_legacy_count={}",
            exe.display(),
            disabled_legacy.len()
        ));
        Ok((exe.display().to_string(), disabled_legacy))
    } else {
        Err(String::from_utf8_lossy(&output.stderr).trim().to_string())
    }
}

#[cfg(not(windows))]
pub fn set_start_with_windows(_enabled: bool) -> Result<(String, Vec<String>), String> {
    Ok(("unsupported".to_string(), Vec::new()))
}

#[cfg(all(test, windows))]
mod startup_tests {
    use super::*;

    #[test]
    fn startup_command_handles_spaces_and_quoted_arguments() {
        let path = r"D:\测试 目录\CXLCoopAnalyzer.exe";
        assert_eq!(startup_exe(path), Some(Path::new(path)));
        assert_eq!(startup_exe(&format!("\"{path}\" --option")), Some(Path::new(path)));
        for invalid in ["", "CXLCoopAnalyzer.exe", "\"unfinished", r"D:\folder\"] {
            assert!(startup_exe(invalid).is_none());
        }
    }

    #[test]
    fn current_target_and_unknown_commands_are_not_replaced() {
        let exe = std::env::current_exe().unwrap();
        assert!(!should_refresh_startup(&format!("\"{}\"", exe.display()), &exe));
        assert!(!should_refresh_startup("not a path", &exe));
    }
}
