#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::backtrace::Backtrace;
use std::io::Write;
use std::time::{SystemTime, UNIX_EPOCH};

fn install_crash_hook() {
    let crash_path = cxl_coop_analyzer_wv2::sidecar::log_dir().join("crash_trace.txt");
    std::panic::set_hook(Box::new(move |info| {
        let ts = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let thread = std::thread::current();
        let thread_name = thread.name().unwrap_or("unnamed");
        let bt = Backtrace::force_capture();
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&crash_path)
        {
            let _ = writeln!(
                f,
                "=== PANIC ts={} pid={} thread={} ===\n{}\nBacktrace:\n{}\n",
                ts,
                std::process::id(),
                thread_name,
                info,
                bt
            );
        }
    }));
}

fn configure_webview2_user_data_folder() {
    // Isolate WebView2 browser profile inside our data dir so Unicode/read-only install
    // paths never fail and cache never collides with any other app.
    let wv2_dir = cxl_coop_analyzer_wv2::sidecar::app_data_dir().join("webview2");
    let _ = std::fs::create_dir_all(&wv2_dir);
    if std::env::var_os("WEBVIEW2_USER_DATA_FOLDER").is_none() {
        std::env::set_var("WEBVIEW2_USER_DATA_FOLDER", &wv2_dir);
    }
}

fn skip_instance_check(args: &[String], isolated: bool) -> bool {
    isolated || args.iter().any(|a| matches!(a.as_str(),
        "--qa-rpc" | "--gate-c-rpc" | "--bench" | "--check-webview2-only"))
}

#[cfg(windows)]
fn different_install(a: &std::path::Path, b: &std::path::Path) -> bool {
    let key = |p: &std::path::Path| {
        let path = p.canonicalize().unwrap_or_else(|_| p.to_owned());
        path.to_string_lossy().trim_start_matches(r"\\?\").to_lowercase()
    };
    key(a) != key(b)
}

#[cfg(windows)]
fn conflicting_install(
    me: &std::path::Path,
    plugin_active: impl FnOnce() -> bool,
    owner_path: impl FnOnce() -> Option<std::path::PathBuf>,
) -> Option<std::path::PathBuf> {
    if !plugin_active() {
        return None;
    }
    owner_path().filter(|other| different_install(me, other))
}

#[cfg(windows)]
fn other_running_install() -> Option<std::path::PathBuf> {
    use std::os::windows::ffi::OsStringExt;
    use windows::core::{w, PWSTR};
    use windows::Win32::Foundation::CloseHandle;
    use windows::Win32::System::Threading::{
        OpenMutexW, OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32,
        PROCESS_QUERY_LIMITED_INFORMATION, SYNCHRONIZATION_SYNCHRONIZE,
    };
    use windows::Win32::UI::WindowsAndMessaging::{FindWindowW, GetWindowThreadProcessId};

    // Use the same lock and event window as tauri-plugin-single-instance on
    // Windows. QA and isolated processes have the same filename but no window
    // of this class. Opening the mutex does not acquire or create it.
    let plugin_active = || {
        let lock = unsafe {
            OpenMutexW(SYNCHRONIZATION_SYNCHRONIZE, false, w!("com.cxlcoop.analyzer-sim"))
        };
        let Ok(lock) = lock else { return false };
        let _ = unsafe { CloseHandle(lock) };
        true
    };
    let owner_path = || {
        // The plugin publishes its mutex just before creating the event window.
        // Match the plugin's bounded wait for simultaneous launches.
        let hwnd = (0..40).find_map(|attempt| {
            if attempt != 0 {
                std::thread::sleep(std::time::Duration::from_millis(25));
            }
            unsafe {
                FindWindowW(w!("com.cxlcoop.analyzer-sic"), w!("com.cxlcoop.analyzer-siw"))
            }.ok()
        })?;
        let mut pid = 0;
        unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
        if pid == 0 || pid == std::process::id() {
            return None;
        }
        let process = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) }.ok()?;
        let mut path = vec![0u16; 32768];
        let mut size = path.len() as u32;
        let query = unsafe {
            QueryFullProcessImageNameW(process, PROCESS_NAME_WIN32, PWSTR(path.as_mut_ptr()), &mut size)
        };
        let _ = unsafe { CloseHandle(process) };
        query.ok()?;
        Some(std::path::PathBuf::from(std::ffi::OsString::from_wide(&path[..size as usize])))
    };
    conflicting_install(&std::env::current_exe().ok()?, plugin_active, owner_path)
}

#[cfg(all(windows, test))]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn only_the_single_instance_owner_can_block_another_install() {
        let current = Path::new(r"D:\new\CXLCoopAnalyzer.exe");
        let older = Path::new(r"D:\old\CXLCoopAnalyzer.exe");
        // An isolated copy alone doesn't register the plugin.
        assert_eq!(conflicting_install(current, || false, || panic!("no owner to query")), None);
        // Even if QA copies coexist, only the registered owner is relevant.
        assert_eq!(conflicting_install(current, || true, || Some(current.into())), None);
        assert_eq!(
            conflicting_install(current, || true, || Some(older.into())),
            Some(older.into())
        );
        // Do not show a misleading path when the owner exits during the probe.
        assert_eq!(conflicting_install(current, || true, || None), None);
    }

    #[test]
    fn instance_check_skips_qa_and_only_rejects_other_paths() {
        assert!(!skip_instance_check(&[], false));
        assert!(skip_instance_check(&[], true));
        for mode in ["--bench", "--gate-c-rpc", "--qa-rpc", "--check-webview2-only"] {
            assert!(skip_instance_check(&[mode.to_owned()], false));
        }
        let me = Path::new(r"D:\中文 目录\CXLCoopAnalyzer.exe");
        assert!(!different_install(me, Path::new(r"\\?\d:\中文 目录\cxlcoopanalyzer.exe")));
        assert!(different_install(me, Path::new(r"D:\旧版\CXLCoopAnalyzer.exe")));
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let check_wv2_only = args.iter().any(|a| a == "--check-webview2-only");
    let qa_rpc = args.iter().any(|a| a == "--qa-rpc");

    // A different installation would otherwise activate the older window and exit silently.
    #[cfg(windows)]
    if !skip_instance_check(&args, std::env::var("CXL_ISOLATED_TEST").as_deref() == Ok("1")) {
        if let Some(other) = other_running_install() {
            let msg = format!(
                "另一个目录中的 CXL Coop Analyzer 正在运行。请先从系统托盘图标退出它，再打开此版本。\n\n\
                 CXL Coop Analyzer is running from another folder. Quit it from its system tray icon, \
                 then open this version again.\n\n{}",
                other.display()
            );
            cxl_coop_analyzer_wv2::takeover::show_error_dialog_and_maybe_open_url(
                "CXL Coop Analyzer", &msg, None,
            );
            return;
        }
    }

    // 1. Check WebView2 Runtime availability before Tauri initializes (never fail silently on older Win10).
    let wv2_probe = cxl_coop_analyzer_wv2::takeover::probe_webview2_runtime();
    if let Err(details) = &wv2_probe {
        let msg = cxl_coop_analyzer_wv2::takeover::webview2_missing_message(details);
        // The data folder must stay untouched until its first-launch backup below.
        if !check_wv2_only && !cxl_coop_analyzer_wv2::sidecar::log_dir()
            .starts_with(cxl_coop_analyzer_wv2::sidecar::app_data_dir())
        {
            cxl_coop_analyzer_wv2::sidecar::append_startup_log(&format!("webview2.missing {details}"));
        }
        if check_wv2_only {
            eprintln!("{msg}");
            std::process::exit(2);
        }
        cxl_coop_analyzer_wv2::takeover::show_error_dialog_and_maybe_open_url(
            "CXL Coop Analyzer",
            &msg,
            Some(cxl_coop_analyzer_wv2::takeover::WEBVIEW2_DOWNLOAD_URL),
        );
        std::process::exit(2);
    }
    let (wv2_ver, wv2_source) = match wv2_probe {
        Ok((ver, source)) => (Some(ver), source),
        Err(_) => (None, "none"),
    };
    if check_wv2_only {
        println!("webview2_ok version={} source={wv2_source}", wv2_ver.unwrap_or_default());
        std::process::exit(0);
    }

    // 2. First-launch verified full backup of existing v35 %LOCALAPPDATA%\CXLCoopAnalyzer BEFORE writing anything.
    let data_dir = cxl_coop_analyzer_wv2::sidecar::app_data_dir();
    let takeover_res = match cxl_coop_analyzer_wv2::takeover::ensure_v35_backup(&data_dir) {
        Ok(val) => val,
        Err(err) => {
            let msg = format!(
                "首次接管数据目录备份校验失败，已中止启动以保护原有数据：\n{err}\n\n\
                 First-launch backup verification failed. Startup aborted to protect existing data:\n{err}"
            );
            if !qa_rpc {
                cxl_coop_analyzer_wv2::takeover::show_error_dialog_and_maybe_open_url(
                    "CXL Coop Analyzer",
                    &msg,
                    None,
                );
            } else {
                eprintln!("{msg}");
            }
            std::process::exit(3);
        }
    };

    // 3. Install Windows Job Object (KILL_ON_JOB_CLOSE) before any child process spawns.
    let job_res = cxl_coop_analyzer_wv2::job::install_kill_on_close_job();
    configure_webview2_user_data_folder();
    install_crash_hook();
    cxl_coop_analyzer_wv2::sidecar::append_startup_log(&format!(
        "entry version={} webview2={} webview2_source={wv2_source} job_ok={} takeover={} exe={}",
        cxl_coop_analyzer_wv2::takeover::APP_VERSION_DISPLAY,
        wv2_ver.as_deref().unwrap_or_default(),
        job_res.is_ok(),
        takeover_res.get("already_done").and_then(|v| v.as_bool()).map(|b| if b { "existing" } else { "fresh_or_backed_up" }).unwrap_or("ok"),
        std::env::current_exe()
            .map(|p| p.display().to_string())
            .unwrap_or_default()
    ));
    cxl_coop_analyzer_wv2::run(wv2_ver);
}
