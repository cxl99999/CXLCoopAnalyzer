//! Python 3.11 Headless Sidecar Manager (-B no-.pyc + CREATE_NO_WINDOW + full-duplex stdio NDJSON).

use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub type EventCallback = Arc<dyn Fn(Value) + Send + Sync>;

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

pub fn append_startup_log(line: &str) {
    let dir = dev_data_dir();
    let _ = std::fs::create_dir_all(&dir);
    let path = dir.join("Logs.txt");
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "STARTUP pid={} {}", std::process::id(), line);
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

struct SidecarProc {
    child: Child,
    stdin: ChildStdin,
    pid: u32,
}

pub struct SidecarManager {
    proc: Mutex<Option<SidecarProc>>,
    pending: Arc<Mutex<HashMap<u64, mpsc::Sender<Value>>>>,
    event_handler: Arc<Mutex<Option<EventCallback>>>,
    next_id: AtomicU64,
}

impl SidecarManager {
    pub fn new() -> Self {
        Self {
            proc: Mutex::new(None),
            pending: Arc::new(Mutex::new(HashMap::new())),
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
        let alive = slot
            .as_mut()
            .and_then(|p| p.child.try_wait().ok())
            .map(|status| status.is_none())
            .unwrap_or(false);
        if alive {
            return Ok(());
        }
        *slot = None;

        let (py_exe, server_py) = locate_sidecar_paths()?;
        let data_dir = dev_data_dir();
        let _ = std::fs::create_dir_all(&data_dir);
        let stderr_path = data_dir.join("sidecar_stderr.log");
        let stderr_file = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&stderr_path)
            .map_err(|e| format!("open sidecar_stderr.log failed: {e}"))?;

        let mut cmd = Command::new(&py_exe);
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

        let mut ready_line = String::new();
        let n = stdout
            .read_line(&mut ready_line)
            .map_err(|e| format!("Failed reading sidecar ready line: {e}"))?;
        if n == 0 {
            return Err("Python sidecar exited before sending ready handshake".to_string());
        }
        append_startup_log(&format!("sidecar.ready sidecar_pid={pid}"));

        // Spawn dedicated full-duplex stdout reader thread so async sidecar events
        // (e.g. new_replay, player_winrates, full_analysis_progress) arrive immediately
        // without interfering with concurrent RPC responses.
        let pending_map = Arc::clone(&self.pending);
        let handler_slot = Arc::clone(&self.event_handler);
        std::thread::Builder::new()
            .name(format!("sidecar-stdout-{pid}"))
            .spawn(move || {
                let mut line = String::new();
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
                                    // Dispatch on a short-lived worker thread so event handling can
                                    // safely invoke sidecar RPCs without blocking stdout reading.
                                    std::thread::spawn(move || cb(parsed));
                                }
                            }
                        }
                        Err(_) => break,
                    }
                }
                // Wake any remaining waiters if sidecar closed unexpectedly
                if let Ok(mut m) = pending_map.lock() {
                    for (_, tx) in m.drain() {
                        let _ = tx.send(json!({"ok": false, "error": "Sidecar stream closed"}));
                    }
                }
            })
            .map_err(|e| format!("Failed spawning sidecar stdout thread: {e}"))?;

        *slot = Some(SidecarProc { child, stdin, pid });
        Ok(())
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
        {
            let mut map = self.pending.lock().map_err(|_| "Pending map poisoned".to_string())?;
            map.insert(id, tx);
        }

        let req = json!({
            "id": id,
            "method": method,
            "params": params,
        });
        let line = serde_json::to_string(&req).map_err(|e| format!("serialize failed: {e}"))?;

        let write_res: Result<(), String> = (|| {
            let mut guard = self.proc.lock().map_err(|_| "Sidecar lock poisoned".to_string())?;
            self.spawn_locked(&mut guard)?;
            let proc = guard.as_mut().ok_or("Sidecar missing after spawn")?;
            if let Err(e) = writeln!(proc.stdin, "{line}").and_then(|_| proc.stdin.flush()) {
                *guard = None;
                return Err(format!("sidecar write failed ({method}): {e}"));
            }
            Ok(())
        })();

        if let Err(e) = write_res {
            if let Ok(mut map) = self.pending.lock() {
                map.remove(&id);
            }
            return Err(e);
        }

        let parsed = match rx.recv_timeout(timeout) {
            Ok(v) => v,
            Err(_) => {
                if let Ok(mut map) = self.pending.lock() {
                    map.remove(&id);
                }
                return Err(format!("sidecar RPC timeout during {method}"));
            }
        };

        if parsed.get("ok").and_then(|v| v.as_bool()) == Some(true) {
            Ok(parsed.get("result").cloned().unwrap_or(Value::Null))
        } else {
            let err = parsed
                .get("error")
                .and_then(|v| v.as_str())
                .unwrap_or("Unknown sidecar error");
            Err(err.to_string())
        }
    }

    pub fn shutdown(&self) {
        if let Ok(mut guard) = self.proc.lock() {
            if let Some(mut s) = guard.take() {
                let req = json!({"id": 999999999u64, "method": "shutdown", "params": {}});
                if let Ok(line) = serde_json::to_string(&req) {
                    let _ = writeln!(s.stdin, "{line}");
                    let _ = s.stdin.flush();
                }
                drop(s.stdin);
                let _ = s.child.wait();
                append_startup_log(&format!("sidecar.stopped sidecar_pid={}", s.pid));
            }
        }
    }

    pub fn sidecar_pid(&self) -> Option<u32> {
        self.proc.lock().ok().and_then(|g| g.as_ref().map(|s| s.pid))
    }
}

impl Drop for SidecarManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

pub fn reveal_file_in_explorer(file_path: &str) -> Result<(), String> {
    let p = Path::new(file_path);
    if !p.exists() {
        return Err(format!("File does not exist: {file_path}"));
    }
    #[cfg(windows)]
    {
        Command::new("explorer.exe")
            .arg(format!("/select,{}", p.display()))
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
