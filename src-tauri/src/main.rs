#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::backtrace::Backtrace;
use std::io::Write;
use std::time::{SystemTime, UNIX_EPOCH};

fn install_crash_hook() {
    let data_dir = cxl_coop_analyzer_wv2::sidecar::dev_data_dir();
    let _ = std::fs::create_dir_all(&data_dir);
    let crash_path = data_dir.join("crash_trace.txt");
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

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let check_wv2_only = args.iter().any(|a| a == "--check-webview2-only");
    let qa_rpc = args.iter().any(|a| a == "--qa-rpc");

    // 1. Check WebView2 Runtime availability before Tauri initializes (never fail silently on older Win10).
    let wv2_ver = cxl_coop_analyzer_wv2::takeover::detect_webview2_runtime();
    if wv2_ver.is_none() {
        let msg = cxl_coop_analyzer_wv2::takeover::webview2_missing_message();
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
    if check_wv2_only {
        println!("webview2_ok version={}", wv2_ver.unwrap_or_default());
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
        "entry version={} webview2={} job_ok={} takeover={} exe={}",
        cxl_coop_analyzer_wv2::takeover::APP_VERSION_DISPLAY,
        wv2_ver.unwrap_or_default(),
        job_res.is_ok(),
        takeover_res.get("already_done").and_then(|v| v.as_bool()).map(|b| if b { "existing" } else { "fresh_or_backed_up" }).unwrap_or("ok"),
        std::env::current_exe()
            .map(|p| p.display().to_string())
            .unwrap_or_default()
    ));
    cxl_coop_analyzer_wv2::run();
}
