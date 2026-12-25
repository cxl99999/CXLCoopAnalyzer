//! Python 3.11 Headless Sidecar Manager (-B no-.pyc + CREATE_NO_WINDOW + full-duplex stdio NDJSON).

use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub type EventCallback = Arc<dyn Fn(Value) + Send + Sync>;

// Keep events in wire order. The stdout reader must remain free to complete RPCs.
fn event_dispatcher(pid: u32) -> Result<mpsc::Sender<(EventCallback, Value)>, String> {
    let (tx, rx) = mpsc::channel::<(EventCallback, Value)>();
    std::thread::Builder::new()
        .name(format!("sidecar-events-{pid}"))
        .spawn(move || {
            for (callback, event) in rx {
                callback(event);
            }
        })
        .map_err(|e| format!("Failed spawning sidecar event thread: {e}"))?;
    Ok(tx)
}

#[test]
fn delayed_first_import_does_not_reorder_updates() {
    let tx = event_dispatcher(0).unwrap();
    let (done, result) = mpsc::channel();
    let handler: EventCallback = Arc::new(move |ev| {
        if ev["n"] == 0 {
            std::thread::sleep(Duration::from_millis(40));
        }
        done.send((std::thread::current().id(), ev["n"].as_u64().unwrap())).unwrap();
    });
    for n in 0..100 {
        assert!(tx.send((handler.clone(), json!({"event":"game_updated", "n":n}))).is_ok());
    }
    let mut threads = std::collections::HashSet::new();
    for n in 0..100 {
        let (thread, value) = result.recv_timeout(Duration::from_secs(2)).unwrap();
        threads.insert(thread);
        assert_eq!(value, n);
    }
    assert_eq!(threads.len(), 1);
}

pub fn app_data_dir() -> PathBuf {
    for env_key in ["CXL_DATA_DIR", "CXL_WV2_DATA_DIR"] {
        if let Ok(override_dir) = std::env::var(env_key) {
            let trimmed = override_dir.trim();
            if !trimmed.is_empty() {
                return PathBuf::from(trimmed);
            }
        }
    }
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        let trimmed = local.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed).join("CXLCoopAnalyzer");
        }
    }
    #[cfg(windows)]
    {
        use windows::Win32::UI::Shell::{SHGetFolderPathW, CSIDL_LOCAL_APPDATA};
        let mut buf = [0u16; 260];
        unsafe {
            if SHGetFolderPathW(None, CSIDL_LOCAL_APPDATA as i32, None, 0, &mut buf).is_ok() {
                let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
                let p = PathBuf::from(String::from_utf16_lossy(&buf[..len]));
                if !p.as_os_str().is_empty() {
                    return p.join("CXLCoopAnalyzer");
                }
            }
        }
    }
    std::env::temp_dir().join("CXLCoopAnalyzer")
}

pub fn dev_data_dir() -> PathBuf {
    app_data_dir()
}

pub fn desktop_dir() -> PathBuf {
    #[cfg(windows)]
    {
        if let Ok(profile) = std::env::var("USERPROFILE") {
            let candidate = PathBuf::from(profile).join("Desktop");
            if candidate.is_dir() {
                return candidate;
            }
        }
    }
    dev_data_dir().join("screenshots")
}

const LOG_FILES: [&str; 5] =
    ["Logs.txt", "sidecar_stderr.log", "sidecar_crash.log", "sidecar_sco.log", "crash_trace.txt"];
const LOG_LIMIT: u64 = 2 * 1024 * 1024;

fn writable_dir(dir: &std::path::Path) -> bool {
    let probe = dir.join(format!(".write_test_{}", std::process::id()));
    std::fs::create_dir_all(dir).is_ok()
        && std::fs::write(&probe, b"").is_ok()
        && std::fs::remove_file(&probe).is_ok()
}

/// `logs` next to the EXE, where players can find it. Falls back to the data folder when the
/// program folder is read-only. Isolated runs and runs with their own data folder stay in it.
pub fn log_dir() -> PathBuf {
    static DIR: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
    DIR.get_or_init(|| {
        let own_data = ["CXL_ISOLATED_TEST", "CXL_DATA_DIR", "CXL_WV2_DATA_DIR"]
            .iter()
            .any(|key| std::env::var(key).is_ok_and(|v| !v.trim().is_empty()));
        let dir = std::env::current_exe()
            .ok()
            .and_then(|exe| exe.parent().map(|p| p.join("logs")))
            .filter(|dir| !own_data && writable_dir(dir))
            .unwrap_or_else(|| dev_data_dir().join("logs"));
        let _ = std::fs::create_dir_all(&dir);
        // One older generation each, so the folder stays small.
        for name in LOG_FILES {
            let path = dir.join(name);
            if std::fs::metadata(&path).is_ok_and(|m| m.len() > LOG_LIMIT) {
                let _ = std::fs::rename(&path, dir.join(format!("{name}.old")));
            }
        }
        dir
    })
    .clone()
}

#[cfg(windows)]
pub fn local_time() -> String {
    let t = unsafe { windows::Win32::System::SystemInformation::GetLocalTime() };
    format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond)
}

#[cfg(not(windows))]
pub fn local_time() -> String {
    String::new()
}

pub fn append_startup_log(line: &str) {
    let path = log_dir().join("Logs.txt");
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "STARTUP {} pid={} {}", local_time(), std::process::id(), line);
    }
}

fn locate_sidecar_paths() -> Result<(PathBuf, PathBuf), String> {
    if let (Ok(py), Ok(srv)) = (
        std::env::var("CXL_WV2_SIDECAR_PY"),
        std::env::var("CXL_WV2_SIDECAR_SCRIPT"),
    ) {
        let py_p = PathBuf::from(py);
        let srv_p = PathBuf::from(srv);
        if py_p.is_file() && srv_p.is_file() {
            return Ok((py_p, srv_p));
        }
    }

    if let Ok(exe) = std::env::current_exe() {
        if let Some(exe_dir) = exe.parent() {
            // 1. Portable delivery layout: prefer pythonw.exe (GUI subsystem, zero conhost.exe)
            let portable_pyw = exe_dir.join("sidecar_runtime").join("pythonw.exe");
            let portable_py = exe_dir.join("sidecar_runtime").join("python.exe");
            let portable_srv = exe_dir.join("sidecar").join("server.py");
            if portable_pyw.is_file() && portable_srv.is_file() {
                return Ok((portable_pyw, portable_srv));
            }
            if portable_py.is_file() && portable_srv.is_file() {
                return Ok((portable_py, portable_srv));
            }
            // 2. Sibling layout when running directly from Cargo target/{debug,release}
            if let Some(build_root) = exe_dir.parent() {
                let build_pyw = build_root.join("sidecar_runtime").join("pythonw.exe");
                let build_py = build_root.join("sidecar_runtime").join("python.exe");
                let sibling_srv = build_root.join("sidecar").join("server.py");
                if build_pyw.is_file() && sibling_srv.is_file() {
                    return Ok((build_pyw, sibling_srv));
                }
                if build_py.is_file() && sibling_srv.is_file() {
                    return Ok((build_py, sibling_srv));
                }
            }
        }
    }

    // 3. Development-only fallback (omitted in release binaries so no local paths are embedded)
    #[cfg(debug_assertions)]
    {
        if let Some(repo_root) = Path::new(env!("CARGO_MANIFEST_DIR")).parent() {
            let dev_srv = repo_root.join("sidecar").join("server.py");
            if let Ok(target_dir) = std::env::var("CARGO_TARGET_DIR") {
                let pyw = PathBuf::from(&target_dir).join("sidecar_runtime").join("pythonw.exe");
                let py = PathBuf::from(&target_dir).join("sidecar_runtime").join("python.exe");
                if pyw.is_file() && dev_srv.is_file() {
                    return Ok((pyw, dev_srv));
                }
                if py.is_file() && dev_srv.is_file() {
                    return Ok((py, dev_srv));
                }
            }
        }
    }

    Err("Could not locate embedded Python 3.11 sidecar runtime (sidecar_runtime/pythonw.exe + sidecar/server.py)".to_string())
}

const READY_TIMEOUT: Duration = Duration::from_secs(60);
pub const STARTUP_RETRY: Duration = Duration::from_secs(5);
const STOP_TIMEOUT: Duration = Duration::from_secs(10);
type Pending = Arc<Mutex<HashMap<u64, mpsc::Sender<Value>>>>;

struct SidecarProc {
    stdin: ChildStdin,
    pid: u32,
    pending: Pending,
}

pub struct SidecarManager {
    pub(crate) telemetry: crate::telemetry_host::Host,
    proc: Mutex<Option<SidecarProc>>,
    // No blocking pipe I/O under this lock. Shutdown can always reach the child
    // even if another thread is waiting for ready or blocked writing a request.
    child: Mutex<Option<Child>>,
    pid: Arc<AtomicU32>,
    closing: AtomicBool,
    last_failure: Mutex<Option<(Instant, String)>>,
    event_handler: Arc<Mutex<Option<EventCallback>>>,
    next_id: AtomicU64,
}

impl SidecarManager {
    pub(crate) fn new(test_mode: bool, webview2: Option<String>) -> Self {
        Self {
            telemetry: crate::telemetry_host::Host::new(test_mode, webview2),
            proc: Mutex::new(None),
            child: Mutex::new(None),
            pid: Arc::new(AtomicU32::new(0)),
            closing: AtomicBool::new(false),
            last_failure: Mutex::new(None),
            event_handler: Arc::new(Mutex::new(None)),
            next_id: AtomicU64::new(1),
        }
    }

    pub fn set_event_handler<F>(&self, handler: F)
    where
        F: Fn(Value) + Send + Sync + 'static,
    {
        *self.event_handler.lock().unwrap() = Some(Arc::new(handler));
    }

    fn spawn_locked(&self, slot: &mut Option<SidecarProc>) -> Result<(), String> {
        if self.closing.load(Ordering::Acquire) {
            return Err("Sidecar is shutting down".to_string());
        }
        if slot.as_ref().is_some_and(|p| Some(p.pid) == self.sidecar_pid()) {
            return Ok(());
        }
        *slot = None;
        // A pre-warm, settings request and games request can queue up together.
        // Share a failed handshake instead of launching one child per queued RPC.
        if let Some((when, error)) = self.last_failure.lock().unwrap().as_ref() {
            if when.elapsed() < STARTUP_RETRY {
                return Err(error.clone());
            }
        }
        self.kill_child();
        match self.start_process() {
            Ok(proc) => {
                *slot = Some(proc);
                *self.last_failure.lock().unwrap() = None;
                Ok(())
            }
            Err(error) => {
                self.kill_child();
                self.telemetry.start_failed();
                *self.last_failure.lock().unwrap() = Some((Instant::now(), error.clone()));
                append_startup_log(&format!("sidecar.start_failed {error}"));
                Err(error)
            }
        }
    }

    fn kill_child(&self) {
        self.pid.store(0, Ordering::Release);
        let child = self.child.lock().unwrap().take();
        if let Some(mut child) = child {
            let _ = child.kill();
        }
    }

    fn start_process(&self) -> Result<SidecarProc, String> {
        let (py_exe, server_py) = locate_sidecar_paths()?;
        let data_dir = dev_data_dir();
        let _ = std::fs::create_dir_all(&data_dir);
        let logs = log_dir();
        let stderr_path = logs.join("sidecar_stderr.log");
        let stderr_file = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&stderr_path)
            .map_err(|e| format!("open sidecar_stderr.log failed: {e}"))?;

        let mut cmd = Command::new(&py_exe);
        cmd.env("CXL_TELEMETRY_HOST", "1").env("CXL_LOG_DIR", &logs);
        if self.telemetry.test_mode {
            cmd.env("CXL_TELEMETRY_TEST", "1");
        }
        // -B: never write .pyc bytecode into the (potentially read-only) installation directory.
        // -I: isolated mode (ignores user PYTHONPATH/PYTHONHOME).
        // -X utf8 -u: force UTF-8 stdio and unbuffered line streaming.
        cmd.arg("-B")
            .arg("-I")
            .arg("-X")
            .arg("utf8")
            .arg("-u")
            .arg(&server_py)
            .arg("--parent-pid")
            .arg(std::process::id().to_string())
            .arg("--data-dir")
            .arg(&data_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(stderr_file));

        #[cfg(windows)]
        {
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Failed to spawn Python sidecar ({}): {e}", py_exe.display()))?;
        let pid = child.id();
        let stdin = child.stdin.take().ok_or("Sidecar stdin missing")?;
        let stdout_raw = child.stdout.take().ok_or("Sidecar stdout missing")?;
        let mut stdout = BufReader::new(stdout_raw);

        {
            let mut active = self.child.lock().unwrap();
            if self.closing.load(Ordering::Acquire) {
                let _ = child.kill();
                return Err("Sidecar is shutting down".to_string());
            }
            *active = Some(child);
            self.pid.store(pid, Ordering::Release);
        }

        let (ready_tx, ready_rx) = mpsc::channel();
        let active_pid = Arc::clone(&self.pid);
        let pending: Pending = Arc::new(Mutex::new(HashMap::new()));

        // Spawn dedicated full-duplex stdout reader thread so async sidecar events
        // (e.g. new_replay, player_winrates, full_analysis_progress) arrive immediately
        // without interfering with concurrent RPC responses.
        let pending_map = Arc::clone(&pending);
        let handler_slot = Arc::clone(&self.event_handler);
        let events = event_dispatcher(pid)?;
        std::thread::Builder::new()
            .name(format!("sidecar-stdout-{pid}"))
            .spawn(move || {
                let mut line = String::new();
                let ready = stdout.read_line(&mut line).ok()
                    .and_then(|_| serde_json::from_str::<Value>(&line).ok())
                    .is_some_and(|message| message["event"] == "ready");
                if ready_tx.send(ready).is_err() || !ready {
                    return;
                }
                loop {
                    line.clear();
                    match stdout.read_line(&mut line) {
                        Ok(0) => break,
                        Ok(_) => {
                            let trimmed = line.trim();
                            if trimmed.is_empty() {
                                continue;
                            }
                            let Ok(parsed) = serde_json::from_str::<Value>(trimmed) else {
                                continue;
                            };
                            if let Some(id) = parsed.get("id").and_then(|v| v.as_u64()) {
                                let tx = pending_map.lock().ok().and_then(|mut m| m.remove(&id));
                                if let Some(tx) = tx {
                                    let _ = tx.send(parsed);
                                }
                            } else if parsed.get("event").is_some() {
                                let cb = handler_slot.lock().ok().and_then(|g| g.clone());
                                if let Some(cb) = cb {
                                    if events.send((cb, parsed)).is_err() {
                                        break;
                                    }
                                }
                            }
                        }
                        Err(_) => break,
                    }
                }
                let _ = active_pid.compare_exchange(pid, 0, Ordering::AcqRel, Ordering::Acquire);
                // Only wake waiters for this generation of the sidecar.
                if let Ok(mut m) = pending_map.lock() {
                    for (_, tx) in m.drain() {
                        let _ = tx.send(json!({"ok": false, "error": "Sidecar stream closed"}));
                    }
                }
            })
            .map_err(|e| format!("Failed spawning sidecar stdout thread: {e}"))?;

        match ready_rx.recv_timeout(READY_TIMEOUT) {
            Ok(true) => {
                self.telemetry.sidecar_ready();
                append_startup_log(&format!("sidecar.ready sidecar_pid={pid}"));
                Ok(SidecarProc { stdin, pid, pending })
            }
            Err(mpsc::RecvTimeoutError::Timeout) => Err(format!(
                "后台引擎启动超时（{0} 秒）。 / Sidecar startup timed out after {0} seconds.",
                READY_TIMEOUT.as_secs()
            )),
            _ => Err("后台引擎未能就绪。 / Sidecar exited or sent an invalid startup response.".to_string()),
        }
    }

    pub fn is_closing(&self) -> bool {
        self.closing.load(Ordering::Acquire)
    }

    pub fn ensure_started(&self) -> Result<u32, String> {
        let mut guard = self.proc.lock().map_err(|_| "Sidecar lock poisoned".to_string())?;
        self.spawn_locked(&mut guard)?;
        Ok(guard.as_ref().map(|p| p.pid).unwrap_or(0))
    }

    pub fn call(&self, method: &str, params: Value) -> Result<Value, String> {
        self.call_timeout(method, params, Duration::from_secs(90))
    }

    pub fn call_timeout(&self, method: &str, params: Value, timeout: Duration) -> Result<Value, String> {
        let id = self.next_id.fetch_add(1, Ordering::SeqCst);
        let (tx, rx) = mpsc::channel::<Value>();
        let req = json!({
            "id": id,
            "method": method,
            "params": params,
        });
        let line = serde_json::to_string(&req).map_err(|e| format!("serialize failed: {e}"))?;

        let pending = {
            let mut guard = self.proc.lock().map_err(|_| "Sidecar lock poisoned".to_string())?;
            self.spawn_locked(&mut guard)?;
            let proc = guard.as_mut().ok_or("Sidecar missing after spawn")?;
            let pending = Arc::clone(&proc.pending);
            pending.lock().map_err(|_| "Pending map poisoned".to_string())?.insert(id, tx);
            if let Err(e) = writeln!(proc.stdin, "{line}").and_then(|_| proc.stdin.flush()) {
                pending.lock().unwrap().remove(&id);
                *guard = None;
                self.kill_child();
                return Err(format!("sidecar write failed ({method}): {e}"));
            }
            pending
        };

        let parsed = match rx.recv_timeout(timeout) {
            Ok(v) => v,
            Err(_) => {
                if let Ok(mut map) = pending.lock() {
                    map.remove(&id);
                }
                self.telemetry.rpc_failed();
                return Err(format!("sidecar RPC timeout during {method}"));
            }
        };

        if parsed.get("ok").and_then(|v| v.as_bool()) == Some(true) {
            Ok(parsed.get("result").cloned().unwrap_or(Value::Null))
        } else {
            self.telemetry.rpc_failed();
            let err = parsed
                .get("error")
                .and_then(|v| v.as_str())
                .unwrap_or("Unknown sidecar error");
            Err(err.to_string())
        }
    }

    /// Only the caller that owns shutdown may exit the host. Repeated close
    /// requests must not cancel a cache flush that is already in progress.
    pub fn shutdown(&self) -> bool {
        if self.closing.swap(true, Ordering::AcqRel) {
            return false;
        }
        self.pid.store(0, Ordering::Release);
        let child = self.child.lock().unwrap().take();
        let Some(mut child) = child else { return true };
        let pid = child.id();
        let deadline = Instant::now() + STOP_TIMEOUT;
        let mut requested = false;
        while matches!(child.try_wait(), Ok(None)) && Instant::now() < deadline {
            // A concurrent RPC or handshake can still hold the pipe on the first
            // attempt. Keep trying until we can request a clean flush or time out.
            if !requested {
                if let Some(mut pipe) = self.proc.try_lock().ok().and_then(|mut g| g.take()) {
                    requested = true;
                    let _ = std::thread::Builder::new().name("sidecar-stop".into()).spawn(move || {
                        let req = json!({"id": 999999999u64, "method": "shutdown", "params": {}});
                        let _ = writeln!(pipe.stdin, "{req}");
                    });
                }
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        if !matches!(child.try_wait(), Ok(Some(_))) {
            let _ = child.kill();
            append_startup_log(&format!("sidecar.forced_stop sidecar_pid={pid}"));
        }
        append_startup_log(&format!("sidecar.stopped sidecar_pid={pid}"));
        true
    }

    pub fn sidecar_pid(&self) -> Option<u32> {
        let pid = self.pid.load(Ordering::Acquire);
        (pid != 0).then_some(pid)
    }
}

impl Drop for SidecarManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

#[cfg(windows)]
fn explorer_selection(path: &Path) -> Command {
    let mut command = Command::new("explorer.exe");
    command.arg("/select,").arg(path);
    command
}

#[test]
#[cfg(windows)]
fn explorer_switch_and_filename_are_separate_arguments() {
    let path = Path::new(r"D:\中文 目录\StarCraft II\one.SC2Replay");
    let command = explorer_selection(path);
    let args: Vec<_> = command.get_args().collect();
    assert_eq!(args, vec![std::ffi::OsStr::new("/select,"), path.as_os_str()]);
}

pub fn reveal_file_in_explorer(file_path: &str) -> Result<(), String> {
    let p = Path::new(file_path);
    if !p.exists() {
        return Err(format!("File does not exist: {file_path}"));
    }
    #[cfg(windows)]
    {
        explorer_selection(p)
            .spawn()
            .map_err(|e| format!("explorer.exe failed: {e}"))?;
    }
    Ok(())
}

pub fn open_url_external(url: &str) -> Result<(), String> {
    if !url.starts_with("https://") && !url.starts_with("http://") {
        return Err("Only http/https URLs are allowed".to_string());
    }
    #[cfg(windows)]
    {
        Command::new("cmd.exe")
            .args(["/C", "start", "", url])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|e| format!("open url failed: {e}"))?;
    }
    Ok(())
}
