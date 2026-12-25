//! CXL Coop Analyzer — Native Desktop Shell (Tauri 2 / WebView2).

pub mod job;
pub mod os_dialogs;
pub mod overlay_win;
pub mod sidecar;
mod startup_ui;
mod telemetry_host;
pub mod takeover;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashSet};
use std::io::{BufRead, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

pub const HOTKEY_KEYS: [&str; 6] = [
    "hotkey_show/hide",
    "hotkey_show",
    "hotkey_hide",
    "hotkey_newer",
    "hotkey_older",
    "hotkey_winrates",
];

pub struct OverlayState {
    pub visible: Mutex<bool>,
    pub click_through: Mutex<bool>,
    pub opacity: Mutex<f64>,
    pub overlay_scale_auto: Mutex<bool>,
    pub overlay_scale: Mutex<u32>,
    pub monitor_index: Mutex<usize>,
    pub width_ratio: Mutex<f64>,
    pub height_ratio: Mutex<f64>,
    pub right_offset: Mutex<i32>,
    pub top_offset: Mutex<i32>,
    pub current_hash: Mutex<Option<String>>,
    pub selected_hash: Mutex<Option<String>>,
    pub last_auto_hash: Mutex<Option<String>>,
    pub ordered_local_hashes: Mutex<Vec<String>>,
    pub language: Mutex<String>,
    pub colors: Mutex<[String; 4]>,
    pub show_charts: Mutex<bool>,
    pub charts: Mutex<Value>,
    pub duration: Mutex<u32>,
    pub force_hide_overlay: Mutex<bool>,
    pub show_mutator_details: Mutex<bool>,
    pub hide_overlay_masteries: Mutex<bool>,
    pub show_player_winrates: Mutex<bool>,
    show_ally_level: Mutex<bool>,
    ally_card_details: Mutex<bool>,
    pub overlay_transitions: Mutex<String>,
    pub screenshot_folder: Mutex<PathBuf>,
    pub minimize_to_tray: Mutex<bool>,
    pub start_minimized: Mutex<bool>,
    device_opt_in: AtomicBool,
    pub active_hotkey: Mutex<String>,
    pub hotkeys: Mutex<BTreeMap<String, Option<String>>>,
    pub hotkey_statuses: Mutex<Vec<Value>>,
    registering_hotkeys: Mutex<()>,
    recording_hotkey: AtomicBool,
    pending_ally: Mutex<Option<Value>>,
    ally_until: Mutex<Option<Instant>>,
    prefer_auto: AtomicBool,
    pub pending_payload: Mutex<Option<Value>>,
    pub proto_clicks: AtomicU32,
    pub auto_hide_gen: AtomicU64,
    pub auto_popup_count: AtomicU32,
    pub qa_mask_auto_overlay: AtomicBool,
    pub render_seq: AtomicU64,
    pub frame_ready_seq: Mutex<u64>,
    pub frame_ready_cv: Condvar,
    pub latest_switch_req: Mutex<Option<(u64, String)>>,
    pub switch_cv: Condvar,
}

impl OverlayState {
    pub fn new() -> Self {
        let ss_dir = os_dialogs::desktop_dir();
        let mut hk_map = BTreeMap::new();
        hk_map.insert("hotkey_show/hide".to_string(), Some("Ctrl+\\".to_string()));
        for k in &HOTKEY_KEYS[1..] {
            hk_map.insert((*k).to_string(), None);
        }
        Self {
            visible: Mutex::new(false),
            click_through: Mutex::new(true),
            opacity: Mutex::new(0.85),
            overlay_scale_auto: Mutex::new(true),
            overlay_scale: Mutex::new(100),
            monitor_index: Mutex::new(1),
            width_ratio: Mutex::new(0.72),
            height_ratio: Mutex::new(1.0),
            right_offset: Mutex::new(0),
            top_offset: Mutex::new(0),
            current_hash: Mutex::new(None),
            selected_hash: Mutex::new(None),
            last_auto_hash: Mutex::new(None),
            ordered_local_hashes: Mutex::new(Vec::new()),
            language: Mutex::new("en".to_string()),
            colors: Mutex::new([
                "#00BB00".to_string(),
                "#FFFF00".to_string(),
                "#FF4B3E".to_string(),
                "#FFDC87".to_string(),
            ]),
            show_charts: Mutex::new(true),
            charts: Mutex::new(json!({
                "army": true,
                "supply": true,
                "kills": true,
                "collection_rate": true,
                "minerals": false,
                "vespene": false,
                "resources": false
            })),
            duration: Mutex::new(60),
            force_hide_overlay: Mutex::new(false),
            show_mutator_details: Mutex::new(false),
            hide_overlay_masteries: Mutex::new(false),
            show_player_winrates: Mutex::new(true),
            show_ally_level: Mutex::new(true),
            ally_card_details: Mutex::new(false),
            overlay_transitions: Mutex::new("always".to_string()),
            screenshot_folder: Mutex::new(ss_dir),
            minimize_to_tray: Mutex::new(true),
            start_minimized: Mutex::new(false),
            device_opt_in: AtomicBool::new(false),
            active_hotkey: Mutex::new("Ctrl+\\".to_string()),
            hotkeys: Mutex::new(hk_map),
            hotkey_statuses: Mutex::new(Vec::new()),
            registering_hotkeys: Mutex::new(()),
            recording_hotkey: AtomicBool::new(false),
            pending_ally: Mutex::new(None),
            ally_until: Mutex::new(None),
            prefer_auto: AtomicBool::new(false),
            pending_payload: Mutex::new(None),
            proto_clicks: AtomicU32::new(0),
            auto_hide_gen: AtomicU64::new(0),
            auto_popup_count: AtomicU32::new(0),
            qa_mask_auto_overlay: AtomicBool::new(false),
            render_seq: AtomicU64::new(0),
            frame_ready_seq: Mutex::new(0),
            frame_ready_cv: Condvar::new(),
            latest_switch_req: Mutex::new(None),
            switch_cv: Condvar::new(),
        }
    }

    pub fn apply_settings_json(&self, s: &Value) {
        if s.get("telemetry_asked").is_some() {
            self.device_opt_in.store(
                s["telemetry_asked"] == true && s["telemetry_device"] == true,
                Ordering::Release,
            );
        }
        if let Some(op) = s.get("overlay_opacity").and_then(|v| v.as_f64()) {
            *self.opacity.lock().unwrap() = op.clamp(0.3, 1.0);
        }
        if let Some(sa) = s.get("overlay_scale_auto").and_then(|v| v.as_bool()) {
            *self.overlay_scale_auto.lock().unwrap() = sa;
        }
        if let Some(sc) = s.get("overlay_scale").and_then(|v| v.as_u64()) {
            *self.overlay_scale.lock().unwrap() = (sc as u32).clamp(70, 200);
        }
        if let Some(ct) = s.get("overlay_click_through").and_then(|v| v.as_bool()) {
            *self.click_through.lock().unwrap() = ct;
        }
        if let Some(mon) = s.get("monitor").and_then(|v| v.as_u64()) {
            *self.monitor_index.lock().unwrap() = mon.max(1) as usize;
        }
        if let Some(wr) = s.get("width").and_then(|v| v.as_f64()) {
            *self.width_ratio.lock().unwrap() = wr.clamp(0.45, 1.0);
        }
        if let Some(hr) = s.get("height").and_then(|v| v.as_f64()) {
            *self.height_ratio.lock().unwrap() = hr.clamp(0.45, 1.0);
        }
        if let Some(ro) = s.get("right_offset").and_then(|v| v.as_i64()) {
            *self.right_offset.lock().unwrap() = ro.clamp(-2000, 2000) as i32;
        }
        if let Some(to) = s.get("top_offset").and_then(|v| v.as_i64()) {
            *self.top_offset.lock().unwrap() = to.clamp(-2000, 2000) as i32;
        }
        *self.language.lock().unwrap() = if s["language"] == "zh" { "zh" } else { "en" }.to_string();
        {
            let mut cols = self.colors.lock().unwrap();
            if let Some(c) = s.get("color_player1").and_then(|v| v.as_str()) {
                cols[0] = c.to_string();
            }
            if let Some(c) = s.get("color_player2").and_then(|v| v.as_str()) {
                cols[1] = c.to_string();
            }
            if let Some(c) = s.get("color_amon").and_then(|v| v.as_str()) {
                cols[2] = c.to_string();
            }
            if let Some(c) = s.get("color_mastery").and_then(|v| v.as_str()) {
                cols[3] = c.to_string();
            }
        }
        if let Some(sc) = s.get("show_charts").and_then(|v| v.as_bool()) {
            *self.show_charts.lock().unwrap() = sc;
        }
        if let Some(ch) = s.get("charts") {
            if ch.is_object() {
                *self.charts.lock().unwrap() = ch.clone();
            }
        }
        if let Some(dur) = s.get("duration").and_then(|v| v.as_u64()) {
            *self.duration.lock().unwrap() = dur.min(600) as u32;
        }
        if let Some(fh) = s.get("force_hide_overlay").and_then(|v| v.as_bool()) {
            *self.force_hide_overlay.lock().unwrap() = fh;
        }
        if let Some(hide) = s.get("hide_overlay_masteries").and_then(|v| v.as_bool()) {
            *self.hide_overlay_masteries.lock().unwrap() = hide;
        }
        if let Some(smd) = s.get("show_mutator_details").and_then(|v| v.as_bool()) {
            *self.show_mutator_details.lock().unwrap() = smd;
        }
        if let Some(spw) = s.get("show_player_winrates").and_then(|v| v.as_bool()) {
            *self.show_player_winrates.lock().unwrap() = spw;
        }
        if let Some(enabled) = s.get("show_ally_level").and_then(Value::as_bool) {
            *self.show_ally_level.lock().unwrap() = enabled;
        }
        if let Some(enabled) = s.get("ally_card_details").and_then(Value::as_bool) {
            *self.ally_card_details.lock().unwrap() = enabled;
        }
        if let Some(ot) = s.get("overlay_transitions").and_then(|v| v.as_str()) {
            *self.overlay_transitions.lock().unwrap() = ot.to_string();
        }
        if let Some(ss) = s.get("screenshot_folder").and_then(|v| v.as_str()) {
            if !ss.trim().is_empty() {
                *self.screenshot_folder.lock().unwrap() = PathBuf::from(ss);
            }
        }
        if let Some(mt) = s.get("minimize_to_tray").and_then(|v| v.as_bool()) {
            *self.minimize_to_tray.lock().unwrap() = mt;
        }
        if let Some(sm) = s.get("start_minimized").and_then(|v| v.as_bool()) {
            *self.start_minimized.lock().unwrap() = sm;
        }
        {
            let mut hk = self.hotkeys.lock().unwrap();
            for key in HOTKEY_KEYS {
                if let Some(val) = s.get(key) {
                    if val.is_null() {
                        hk.insert(key.to_string(), None);
                    } else if let Some(txt) = val.as_str() {
                        let trimmed = txt.trim();
                        if trimmed.is_empty() {
                            hk.insert(key.to_string(), None);
                        } else {
                            hk.insert(key.to_string(), Some(trimmed.to_string()));
                        }
                    }
                }
            }
            if let Some(Some(primary)) = hk.get("hotkey_show/hide") {
                *self.active_hotkey.lock().unwrap() = primary.clone();
            } else {
                *self.active_hotkey.lock().unwrap() = "Not set".to_string();
            }
        }
    }

    pub fn build_init_payload(&self) -> Value {
        let cols = self.colors.lock().unwrap().clone();
        let show_charts = *self.show_charts.lock().unwrap();
        let mut charts = self.charts.lock().unwrap().clone();
        if !show_charts {
            if let Some(obj) = charts.as_object_mut() {
                for (_, v) in obj.iter_mut() {
                    *v = Value::Bool(false);
                }
            }
        }
        let monitors = overlay_win::enumerate_monitors();
        let idx = *self.monitor_index.lock().unwrap();
        let work_ratio = monitors
            .get(idx.saturating_sub(1))
            .or_else(|| monitors.first())
            .map(|m| (m.work_height as f64 / m.height.max(1) as f64).clamp(0.5, 1.0))
            .unwrap_or(0.96);
        let scale_auto = *self.overlay_scale_auto.lock().unwrap();
        let scale_pct = (*self.overlay_scale.lock().unwrap()).clamp(70, 200);
        let eff_scale = if scale_auto { 1.0 } else { (scale_pct as f64) / 100.0 };
        json!({
            "initEvent": true,
            "colors": cols,
            "duration": *self.duration.lock().unwrap(),
            "charts": charts,
            "language": self.language.lock().unwrap().clone(),
            "opacity": *self.opacity.lock().unwrap(),
            "clickThrough": *self.click_through.lock().unwrap(),
            "hideOverlayMasteries": *self.hide_overlay_masteries.lock().unwrap(),
            "showMutatorDetails": *self.show_mutator_details.lock().unwrap(),
            "showAllyLevel": *self.show_ally_level.lock().unwrap(),
            "allyCardDetails": *self.ally_card_details.lock().unwrap(),
            "workHeightRatio": work_ratio,
            "overlayScaleAuto": scale_auto,
            "overlayScale": eff_scale,
            "overlayScalePercent": scale_pct,
            "overlayTransitions": self.overlay_transitions.lock().unwrap().clone(),
        })
    }
}

pub fn ensure_overlay_window(app: &AppHandle, page: &str) -> Result<WebviewWindow, String> {
    if let Some(win) = app.get_webview_window("overlay") {
        return Ok(win);
    }
    let win = WebviewWindowBuilder::new(app, "overlay", WebviewUrl::App(page.into()))
        .data_directory(sidecar::app_data_dir().join("webview2"))
        .title("CXL Coop Analyzer Overlay")
        .transparent(true)
        .decorations(false)
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .visible(false)
        .focused(false)
        .inner_size(1460.0, 1079.0)
        .build()
        .map_err(|e| format!("Failed to build overlay window: {e}"))?;

    #[cfg(windows)]
    {
        let _ = overlay_win::configure_overlay_window(&win, true);
    }
    Ok(win)
}

fn current_overlay_rect(state: &OverlayState) -> (i32, i32, i32, i32) {
    let monitors = overlay_win::enumerate_monitors();
    let idx = *state.monitor_index.lock().unwrap();
    let wr = *state.width_ratio.lock().unwrap();
    let hr = *state.height_ratio.lock().unwrap();
    let ro = *state.right_offset.lock().unwrap();
    let to = *state.top_offset.lock().unwrap();
    let mon = monitors
        .get(idx.saturating_sub(1))
        .or_else(|| monitors.first())
        .cloned()
        .unwrap_or(overlay_win::MonitorDesc {
            index: 1,
            name: "DEFAULT".into(),
            primary: true,
            x: 0,
            y: 0,
            width: 1920,
            height: 1080,
            work_x: 0,
            work_y: 0,
            work_width: 1920,
            work_height: 1040,
            dpi_x: 96,
            dpi_y: 96,
            scale_percent: 100,
        });
    overlay_win::compute_overlay_rect(&mon, wr, hr, ro, to)
}

fn push_overlay_state_to_main(app: &AppHandle, state: &OverlayState) {
    let payload = json!({
        "visible": *state.visible.lock().unwrap(),
        "hash": state.current_hash.lock().unwrap().clone(),
        "clickThrough": *state.click_through.lock().unwrap(),
        "opacity": *state.opacity.lock().unwrap(),
        "autoPopupCount": state.auto_popup_count.load(Ordering::SeqCst),
    });
    let _ = app.emit("overlay:state", payload);
}

fn wait_for_overlay_frame(state: &OverlayState, target_seq: u64, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    let mut guard = state.frame_ready_seq.lock().unwrap();
    while *guard < target_seq {
        if state.render_seq.load(Ordering::SeqCst) != target_seq {
            return false;
        }
        let now = Instant::now();
        if now >= deadline {
            return false;
        }
        let (next_guard, res) = state
            .frame_ready_cv
            .wait_timeout(guard, deadline.saturating_duration_since(now))
            .unwrap();
        guard = next_guard;
        if res.timed_out() {
            return *guard >= target_seq;
        }
    }
    true
}

// A replay and an ally card share a native window but have independent lifetimes.
// Track committed display changes, not render requests. A failed lookup advances
// render_seq but must not cancel the only worker that closes a card-only window.
fn hide_when_idle(app: &AppHandle, state: &OverlayState, generation: u64) {
    loop {
        let until = state.ally_until.lock().unwrap();
        if state.auto_hide_gen.load(Ordering::SeqCst) != generation || *state.visible.lock().unwrap() {
            return;
        }
        let remaining = until.map(|t| t.saturating_duration_since(Instant::now())).unwrap_or_default();
        if remaining.is_zero() {
            if let Some(win) = app.get_webview_window("overlay") {
                let _ = overlay_win::hide_overlay(&win);
            }
            return;
        }
        drop(until);
        std::thread::sleep(remaining);
    }
}

fn hide_overlay_clean(app: &AppHandle, state: &Arc<OverlayState>) -> Result<(), String> {
    hide_replay_layer(app, state, true)
}

fn hide_replay_layer(app: &AppHandle, state: &Arc<OverlayState>, dismiss_ally: bool) -> Result<(), String> {
    let generation = state.auto_hide_gen.fetch_add(1, Ordering::SeqCst) + 1;
    // Order the dismissal and the pending slot together. Cards requested after
    // this point carry at least hide_seq, even if JS receives the calls reversed.
    let hide_seq = {
        let mut until = state.ally_until.lock().unwrap();
        if dismiss_ally {
            *until = None;
            state.pending_ally.lock().unwrap().take();
        }
        state.render_seq.fetch_add(1, Ordering::SeqCst) + 1
    };
    *state.visible.lock().unwrap() = false;
    *state.latest_switch_req.lock().unwrap() = None;
    push_overlay_state_to_main(app, state);

    if let Some(win) = app.get_webview_window("overlay") {
        let _ = win.eval(&format!(
            "if (window.cxlPrepareHide) {{ window.cxlPrepareHide({hide_seq}, {dismiss_ally}); }}"
        ));
        // Non-blocking waiter: hide the native HWND only AFTER the 500ms ease-in fade-out finishes
        // and only if no newer show superseded this hide request.
        let app_t = app.clone();
        let st_t = Arc::clone(state);
        std::thread::Builder::new()
            .name(format!("overlay-hide-{hide_seq}"))
            .spawn(move || {
                let _ = wait_for_overlay_frame(&st_t, hide_seq, Duration::from_millis(1200));
                hide_when_idle(&app_t, &st_t, generation);
            })
            .ok();
    }
    Ok(())
}

fn snap_overlay_opaque_before_capture(win: &WebviewWindow, state: &Arc<OverlayState>) {
    if !*state.visible.lock().unwrap() {
        return;
    }
    let snap_seq = state.render_seq.fetch_add(1, Ordering::SeqCst) + 1;
    let _ = win.eval(&format!(
        "if (window.cxlSnapOpaqueForCapture) {{ window.cxlSnapOpaqueForCapture({snap_seq}); }}"
    ));
    let _ = wait_for_overlay_frame(state, snap_seq, Duration::from_millis(300));
}

fn render_event_on_overlay(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    event: Value,
    replay_hash: &str,
    auto_hide_seconds: Option<u32>,
) -> Result<Value, String> {
    render_event_on_overlay_opts(app, state, event, replay_hash, auto_hide_seconds, None, false)
}

fn render_event_on_overlay_with_seq(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    event: Value,
    replay_hash: &str,
    auto_hide_seconds: Option<u32>,
    expected_seq: Option<u64>,
) -> Result<Value, String> {
    render_event_on_overlay_opts(app, state, event, replay_hash, auto_hide_seconds, expected_seq, false)
}

fn render_event_on_overlay_opts(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    mut event: Value,
    replay_hash: &str,
    auto_hide_seconds: Option<u32>,
    expected_seq: Option<u64>,
    force_refresh: bool,
) -> Result<Value, String> {
    let seq = match expected_seq {
        Some(s) => {
            if state.render_seq.load(Ordering::SeqCst) != s {
                return Ok(json!({ "visible": *state.visible.lock().unwrap(), "stale": true }));
            }
            s
        }
        None => state.render_seq.fetch_add(1, Ordering::SeqCst) + 1,
    };

    if state.qa_mask_auto_overlay.load(Ordering::SeqCst) {
        if let Some(obj) = event.as_object_mut() {
            if obj.contains_key("main") {
                obj.insert("main".into(), json!("测试甲"));
            }
            if obj.contains_key("ally") {
                obj.insert("ally".into(), json!("测试乙"));
            }
        }
    }

    let existed = app.get_webview_window("overlay").is_some();
    let was_visible = *state.visible.lock().unwrap();
    let win = ensure_overlay_window(app, "assets/overlay.html")?;
    let hwnd_visible = overlay_win::inspect_overlay(&win).map(|i| i.visible).unwrap_or(false);
    let init_payload = state.build_init_payload();
    let ct = *state.click_through.lock().unwrap();
    let op = *state.opacity.lock().unwrap();
    let rect = current_overlay_rect(state);

    // Do not commit a new generation until the native window can be shown.
    // Serialize the reveal with the card deadline check in hide_when_idle.
    let until = state.ally_until.lock().unwrap();
    if state.render_seq.load(Ordering::SeqCst) != seq {
        return Ok(json!({ "visible": *state.visible.lock().unwrap(), "stale": true }));
    }
    if !was_visible || !hwnd_visible {
        overlay_win::show_overlay_no_activate(&win, rect, ct)?;
    }
    let my_gen = if force_refresh {
        state.auto_hide_gen.load(Ordering::SeqCst)
    } else {
        state.auto_hide_gen.fetch_add(1, Ordering::SeqCst) + 1
    };

    *state.visible.lock().unwrap() = true;
    *state.current_hash.lock().unwrap() = Some(replay_hash.to_string());
    drop(until);
    push_overlay_state_to_main(app, state);

    let payload = json!({
        "init": init_payload,
        "event": event,
        "opacity": op,
        "clickThrough": ct,
        "autoHideSeconds": auto_hide_seconds.unwrap_or(0),
        "renderSeq": seq,
        "forceRefresh": force_refresh,
    });
    *state.pending_payload.lock().unwrap() = Some(payload.clone());
    let payload_str = serde_json::to_string(&payload).map_err(|e| e.to_string())?;
    let js = format!(
        "window.__cxlPending = {payload_str}; \
         if (window.cxlRenderReplay) {{ window.cxlRenderReplay(window.__cxlPending); }}"
    );
    let _ = win.eval(&js);

    // Keep the ordered sidecar dispatcher independent of the WebView frame wait.
    let timeout = Duration::from_millis(if existed { 450 } else { 1500 });
    if let Some(secs) = auto_hide_seconds {
        if secs > 0 {
            let app_t = app.clone();
            let st_t = Arc::clone(state);
            std::thread::Builder::new()
                .name(format!("overlay-autohide-{my_gen}"))
                .spawn(move || {
                    let _ = wait_for_overlay_frame(&st_t, seq, timeout);
                    if st_t.auto_hide_gen.load(Ordering::SeqCst) != my_gen {
                        return;
                    }
                    std::thread::sleep(Duration::from_secs(secs as u64));
                    if st_t.auto_hide_gen.load(Ordering::SeqCst) == my_gen {
                        let _ = hide_replay_layer(&app_t, &st_t, false);
                        sidecar::append_startup_log(&format!(
                            "overlay.auto_hidden gen={my_gen} after_s={secs}"
                        ));
                    }
                })
                .ok();
        }
    } else {
        let _ = wait_for_overlay_frame(state, seq, timeout);
        if state.render_seq.load(Ordering::SeqCst) != seq {
            return Ok(json!({ "visible": *state.visible.lock().unwrap(), "stale": true }));
        }
    }

    Ok(json!({
        "visible": true,
        "hash": replay_hash,
        "rect": [rect.0, rect.1, rect.2, rect.3],
        "clickThrough": ct,
        "opacity": op,
        "autoHideSeconds": auto_hide_seconds.unwrap_or(0),
        "renderSeq": seq,
    }))
}

fn spawn_overlay_switch_worker(
    app: AppHandle,
    state: Arc<OverlayState>,
    sidecar_mgr: Arc<sidecar::SidecarManager>,
) {
    std::thread::Builder::new()
        .name("overlay-switch-worker".to_string())
        .spawn(move || loop {
            let req = {
                let mut guard = state.latest_switch_req.lock().unwrap();
                while guard.is_none() {
                    guard = state.switch_cv.wait(guard).unwrap();
                }
                guard.take()
            };
            let Some((seq, hash)) = req else { continue };
            if state.render_seq.load(Ordering::SeqCst) != seq || !*state.visible.lock().unwrap() {
                continue;
            }
            if state.current_hash.lock().unwrap().as_deref() == Some(hash.as_str()) {
                continue;
            }
            let event = match sidecar_mgr.call("get_overlay_event", json!({ "hash": hash })) {
                Ok(ev) => ev,
                Err(_) => continue,
            };
            if state.render_seq.load(Ordering::SeqCst) != seq || !*state.visible.lock().unwrap() {
                continue;
            }
            let _ = render_event_on_overlay_with_seq(&app, &state, event, &hash, None, Some(seq));
        })
        .ok();
}

fn render_and_show_replay_overlay(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    sidecar_mgr: &sidecar::SidecarManager,
    replay_hash: &str,
) -> Result<Value, String> {
    let seq = state.render_seq.fetch_add(1, Ordering::SeqCst) + 1;
    // Fast-path: reuse cached payload for the same replay hash (e.g. rapid mid-fade toggle reversal)
    let cached_event = {
        let guard = state.pending_payload.lock().unwrap();
        guard.as_ref().and_then(|p| {
            let ev = p.get("event")?;
            if ev.get("hash").and_then(|v| v.as_str()) == Some(replay_hash) {
                Some(ev.clone())
            } else {
                None
            }
        })
    };
    let event = match cached_event {
        Some(ev) => ev,
        None => sidecar_mgr.call("get_overlay_event", json!({ "hash": replay_hash }))?,
    };
    render_event_on_overlay_with_seq(app, state, event, replay_hash, None, Some(seq))
}

fn shortcut_target(state: &OverlayState) -> Option<String> {
    let auto = state.last_auto_hash.lock().unwrap().clone();
    let selected = state.selected_hash.lock().unwrap().clone();
    if state.prefer_auto.load(Ordering::SeqCst) {
        auto.or(selected)
    } else {
        selected.or(auto)
    }
}

fn toggle_overlay_for_hash(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    sidecar_mgr: &sidecar::SidecarManager,
    requested_hash: Option<String>,
) -> Result<Value, String> {
    let visible = *state.visible.lock().unwrap();
    let current = state.current_hash.lock().unwrap().clone();
    let card_only = !visible && requested_hash.is_none()
        && state.ally_until.lock().unwrap().is_some_and(|t| t > Instant::now());
    if card_only || (visible && (requested_hash.is_none() || requested_hash == current)) {
        hide_overlay_clean(app, state)?;
        return Ok(json!({ "visible": false, "hash": current }));
    }

    let target = requested_hash.or_else(|| shortcut_target(state)).or(current);
    let hash = target.ok_or_else(|| "No replay selected to display on overlay".to_string())?;
    render_and_show_replay_overlay(app, state, sidecar_mgr, &hash)
}

fn show_ally_summary(app: &AppHandle, state: &Arc<OverlayState>, data: &Value) -> Result<(), String> {
    let win = ensure_overlay_window(app, "assets/overlay.html")?;
    let init = state.build_init_payload();
    {
        let mut until = state.ally_until.lock().unwrap();
        *until = Some(Instant::now() + Duration::from_secs(13));
        *state.pending_ally.lock().unwrap() = Some(json!({
            "init": init,
            "playerEvent": true,
            "renderSeq": state.render_seq.load(Ordering::SeqCst),
            "data": data,
        }));
    }
    // A newly created WebView may still be navigating. It also drains this slot on load.
    let _ = win.eval("window.cxlTakePendingAlly?.()");
    let ct = *state.click_through.lock().unwrap();
    overlay_win::show_overlay_no_activate(&win, current_overlay_rect(state), ct)?;
    if !*state.visible.lock().unwrap() {
        let generation = state.auto_hide_gen.load(Ordering::SeqCst);
        let app = app.clone();
        let state = Arc::clone(state);
        std::thread::spawn(move || hide_when_idle(&app, &state, generation));
    }
    Ok(())
}

// Two local perspectives can change which file represents an existing match.
fn update_navigation(list: &mut Vec<String>, old: Option<&str>, new: &str, insert: Option<usize>) {
    let previous = old.filter(|h| *h != new);
    if let Some(index) = list.iter().position(|h| Some(h.as_str()) == previous) {
        list[index] = new.to_string();
        let mut i = 0;
        list.retain(|h| {
            let keep = h != new || i == index;
            i += 1;
            keep
        });
    } else if let Some(index) = insert {
        list.retain(|h| h != new);
        list.insert(index.min(list.len()), new.to_string());
    }
}

fn reconcile_hash(state: &OverlayState, ev: &Value, hash: &str, insert: Option<usize>) {
    let previous = ev.get("prev_hash").and_then(Value::as_str);
    update_navigation(&mut state.ordered_local_hashes.lock().unwrap(), previous, hash, insert);
    if let Some(old) = previous.filter(|h| *h != hash) {
        for slot in [&state.selected_hash, &state.current_hash, &state.last_auto_hash] {
            let mut value = slot.lock().unwrap();
            if value.as_deref() == Some(old) {
                *value = Some(hash.to_string());
            }
        }
    }
}

#[cfg(test)]
#[test]
fn replacing_a_representative_preserves_its_position() {
    let mut list = vec!["a".into(), "b".into(), "c".into()];
    update_navigation(&mut list, Some("b"), "d", Some(0));
    assert_eq!(list, ["a", "d", "c"]);
    update_navigation(&mut list, Some("c"), "a", None);
    assert_eq!(list, ["d", "a"]);
    update_navigation(&mut list, None, "e", Some(1));
    assert_eq!(list, ["d", "e", "a"]);
}

// A library snapshot contains updated stats but no live session information.
fn retain_live_fields(fresh: &mut Value, current: &Value) {
    if current["newReplay"] == true && fresh.is_object() {
        for key in ["newReplay", "Victory", "Defeat", "fastest"] {
            if let Some(value) = current.get(key) {
                fresh[key] = value.clone();
            }
        }
    }
}

#[cfg(test)]
#[test]
fn live_refresh_preserves_record_and_session_only_for_live_replays() {
    let live = json!({"newReplay":true,"Victory":1,"Defeat":0,"fastest":true,"mainkills":4});
    let mut updated = json!({"mainkills":12});
    retain_live_fields(&mut updated, &live);
    assert_eq!(updated, json!({"newReplay":true,"Victory":1,"Defeat":0,"fastest":true,"mainkills":12}));
    let mut history = json!({"mainkills":12});
    retain_live_fields(&mut history, &json!({"Victory":1}));
    assert_eq!(history, json!({"mainkills":12}));
}

fn handle_sidecar_event(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    sidecar_mgr: &Arc<sidecar::SidecarManager>,
    ev: Value,
) {
    let kind = ev.get("event").and_then(|v| v.as_str()).unwrap_or("");
    match kind {
        "update_result" => {
            let _ = app.emit_to("main", "updates:result", ev);
        }
        "feedback_result" => {
            let _ = app.emit_to("main", "feedback:result", ev);
        }
        "feedback_outbox" => {
            let _ = app.emit_to("main", "feedback:outbox", ev);
        }
        "new_replay" => {
            let replay_row = ev.get("replay").cloned().unwrap_or(Value::Null);
            let counts = ev.get("counts").cloned().unwrap_or(Value::Null);
            let session_games = ev.get("session_games").cloned().unwrap_or(Value::Null);
            let mut overlay_event = ev.get("overlay_event").cloned().unwrap_or(Value::Null);
            let hash = overlay_event
                .get("hash")
                .and_then(|v| v.as_str())
                .or_else(|| replay_row.get("hash").and_then(|v| v.as_str()))
                .unwrap_or("")
                .to_string();

            // An overlay-only map has no library entry to navigate to later.
            if !hash.is_empty() && replay_row.get("hash").and_then(Value::as_str).is_some() {
                *state.last_auto_hash.lock().unwrap() = Some(hash.clone());
                state.prefer_auto.store(true, Ordering::SeqCst);
                reconcile_hash(state, &ev, &hash, Some(0));
            }

            let _ = app.emit(
                "games:new_replay",
                json!({
                    "replay": replay_row,
                    "prev_hash": ev.get("prev_hash"),
                    "counts": counts,
                    "session_games": session_games,
                }),
            );

            let force_hide = *state.force_hide_overlay.lock().unwrap()
                || ev.get("force_hide").and_then(|v| v.as_bool()).unwrap_or(false);
            if !force_hide && overlay_event.is_object() {
                if state.qa_mask_auto_overlay.load(Ordering::SeqCst) {
                    if let Some(obj) = overlay_event.as_object_mut() {
                        if obj.contains_key("main") {
                            obj.insert("main".into(), json!("测试甲"));
                        }
                        if obj.contains_key("ally") {
                            obj.insert("ally".into(), json!("测试乙"));
                        }
                    }
                }
                let dur = *state.duration.lock().unwrap();
                match render_event_on_overlay(app, state, overlay_event, &hash, Some(dur)) {
                    Ok(res) => {
                        let count = state.auto_popup_count.fetch_add(1, Ordering::SeqCst) + 1;
                        let _ = app.emit(
                            "overlay:auto_shown",
                            json!({
                                "hash": hash,
                                "duration": dur,
                                "autoPopupCount": count,
                                "rect": res.get("rect"),
                            }),
                        );
                        sidecar::append_startup_log(&format!(
                            "overlay.auto_shown count={count} hash={hash} duration={dur}s"
                        ));
                    }
                    Err(e) => {
                        sidecar::append_startup_log(&format!("overlay.auto_show_failed err={e}"));
                    }
                }
            }
        }
        "ally_index_updated" => {
            let _ = app.emit("stats:ally_index_updated", ());
        }
        "player_winrates" => {
            let show_pw = *state.show_player_winrates.lock().unwrap();
            let force_hide = *state.force_hide_overlay.lock().unwrap();
            if show_pw && !force_hide {
                if let Some(data) = ev.get("data") {
                    let _ = show_ally_summary(app, state, data);
                }
            }
        }
        "full_analysis_progress" => {
            let _ = app.emit("stats:full_analysis_progress", ev);
        }
        "game_updated" => {
            let updated_hash = ev
                .get("hash")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            if !updated_hash.is_empty() {
                let insert = ev.get("startup_import").and_then(Value::as_bool).unwrap_or(false)
                    .then(|| ev.get("local_index").and_then(Value::as_u64).unwrap_or(0) as usize);
                reconcile_hash(state, &ev, &updated_hash, insert);
            }
            let _ = app.emit("games:updated", &ev);
            if !updated_hash.is_empty() {
                let previous = ev.get("prev_hash").and_then(Value::as_str);
                let is_copy = ev["startup_import"] == true && previous.is_some();
                let should_refresh_overlay = *state.visible.lock().unwrap()
                    && state.current_hash.lock().unwrap().as_deref() == Some(updated_hash.as_str());
                {
                    let mut guard = state.pending_payload.lock().unwrap();
                    if let Some(event) = guard.as_mut().and_then(|p| p.get_mut("event")) {
                        let hash = event["hash"].as_str();
                        if hash == Some(&updated_hash) || (hash.is_some() && hash == previous) {
                            if is_copy || should_refresh_overlay {
                                event["hash"] = json!(updated_hash);
                            } else {
                                *guard = None;
                            }
                        }
                    }
                }
                // A second local perspective is a navigation change only. Replaying
                // the library entry here would also swap the two local commanders.
                if is_copy {
                    if let Some(old) = previous.filter(|old| *old != updated_hash) {
                        if let Some(win) = app.get_webview_window("overlay") {
                            let pair = json!([old, updated_hash]);
                            let _ = win.eval(&format!("window.cxlRebindReplay?.(...{pair});"));
                        }
                    }
                    return;
                }
                if should_refresh_overlay {
                    let app_r = app.clone();
                    let st_r = Arc::clone(state);
                    let sc_r = Arc::clone(sidecar_mgr);
                    let h_r = updated_hash.clone();
                    std::thread::Builder::new()
                        .name("overlay-live-refresh".to_string())
                        .spawn(move || {
                            if let Ok(mut fresh_ev) = sc_r.call("get_overlay_event", json!({ "hash": h_r })) {
                                if *st_r.visible.lock().unwrap()
                                    && st_r.current_hash.lock().unwrap().as_deref() == Some(h_r.as_str())
                                {
                                    let seq = st_r.render_seq.load(Ordering::SeqCst);
                                    if let Some(payload) = st_r.pending_payload.lock().unwrap().as_ref() {
                                        let current = &payload["event"];
                                        if current["hash"].as_str() == Some(&h_r) {
                                            retain_live_fields(&mut fresh_ev, current);
                                        }
                                    }
                                    // A switch or hide issued during the refresh wins.
                                    if let Ok(previous) = st_r.render_seq.compare_exchange(
                                        seq, seq + 1, Ordering::SeqCst, Ordering::SeqCst,
                                    ) {
                                        let _ = render_event_on_overlay_opts(
                                            &app_r, &st_r, fresh_ev, &h_r, None, Some(previous + 1), true,
                                        );
                                    }
                                }
                            }
                        })
                        .ok();
                }
            }
        }
        "backfill_progress" => {
            let _ = app.emit("games:backfill_progress", ev);
        }
        "upload_status" => {
            if let Some(resp) = ev.get("response").and_then(|v| v.as_str()) {
                if let Some(win) = app.get_webview_window("overlay") {
                    let arg = serde_json::to_string(resp).unwrap_or_else(|_| "\"Error\"".to_string());
                    let _ = win.eval(&format!("if (typeof uploadStatus === 'function') {{ uploadStatus({arg}); }}"));
                }
            }
        }
        _ => {}
    }
}

#[tauri::command]
fn app_info(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Value {
    json!({
        "name": "CXL Coop Analyzer",
        "version": takeover::APP_VERSION_DISPLAY,
        "homepage": "https://cxlcoop.com",
        "upstream_url": "https://github.com/FluffyMaguro/SC2_Coop_Overlay",
        "data_dir": sidecar::app_data_dir().display().to_string(),
        "pid": std::process::id(),
        "sidecar_pid": sidecar_mgr.sidecar_pid(),
        "hotkey": state.active_hotkey.lock().unwrap().clone(),
        "monitors": overlay_win::enumerate_monitors(),
    })
}

#[tauri::command]
fn list_monitors() -> Vec<overlay_win::MonitorDesc> {
    overlay_win::enumerate_monitors()
}

// Only called after opt-in, or to prepare an explicitly requested local preview.
// The WebView cannot supply hardware, an endpoint, or an arbitrary sidecar method.
fn provide_hardware(st: &OverlayState, sc: &sidecar::SidecarManager) -> Result<(), String> {
    let index = st.monitor_index.lock().map(|i| *i).unwrap_or(1);
    let hardware = sc.telemetry.hardware(index);
    sc.call_timeout("telemetry_hardware", json!({ "hardware": hardware }), Duration::from_secs(5))?;
    Ok(())
}

fn refresh_hardware(st: &Arc<OverlayState>, sc: &Arc<sidecar::SidecarManager>) {
    if !st.device_opt_in.load(Ordering::Acquire) || sc.telemetry.first_frame.get().is_none() {
        return;
    }
    let (st, sc) = (Arc::clone(st), Arc::clone(sc));
    tauri::async_runtime::spawn_blocking(move || {
        if !sc.is_closing() && st.device_opt_in.load(Ordering::Acquire) {
            let _ = provide_hardware(&st, &sc);
        }
    });
}

#[tauri::command]
async fn telemetry(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    action: String,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    match action.as_str() {
        "prompt" | "shown" | "guide" => {
            let enabled = if action == "guide" {
                sc.telemetry.guide_enabled()
            } else {
                sc.telemetry.prompt_enabled()
            };
            if !enabled {
                return Ok(Value::Null);
            }
            let visible = sc.telemetry.startup_complete.load(Ordering::Acquire)
                && app.get_webview_window("main").is_some_and(|w| {
                    w.is_visible().unwrap_or(false) && !w.is_minimized().unwrap_or(true)
                });
            if visible && action == "shown" {
                sc.telemetry.prompt_open.store(true, Ordering::Release);
            }
            return Ok(json!(visible));
        }
        "closed" => {
            sc.telemetry.prompt_open.store(false, Ordering::Release);
            return Ok(Value::Null);
        }
        "status" | "preview" | "forget" => {}
        _ => return Err("Unknown upload action".into()),
    }
    tauri::async_runtime::spawn_blocking(move || {
        if action == "preview" {
            provide_hardware(&st, &sc)?;
        }
        let result = sc.call(&format!("telemetry_{action}"), json!({}))?;
        if action == "forget" {
            st.device_opt_in.store(false, Ordering::Release);
        }
        Ok(result)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_games(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let res = sc.call("get_games", json!({}))?;
        if let Some(arr) = res.get("games").and_then(|v| v.as_array()) {
            let local_hashes: Vec<String> = arr
                .iter()
                .filter(|g| g.get("archived") == Some(&Value::Bool(false)))
                .filter_map(|g| g.get("hash").and_then(|h| h.as_str()).map(|s| s.to_string()))
                .collect();
            let available = |h: &String| arr.iter().any(|g| g["hash"].as_str() == Some(h.as_str()));
            for slot in [&st.selected_hash, &st.last_auto_hash, &st.current_hash] {
                let mut value = slot.lock().unwrap();
                if value.as_ref().is_some_and(|h| !available(h)) {
                    *value = None;
                }
            }
            if st.selected_hash.lock().unwrap().is_none() {
                if let Some(first) = local_hashes.first().cloned().or_else(|| {
                    arr.first()
                        .and_then(|g| g.get("hash"))
                        .and_then(|h| h.as_str())
                        .map(|s| s.to_string())
                }) {
                    *st.selected_hash.lock().unwrap() = Some(first);
                }
            }
            *st.ordered_local_hashes.lock().unwrap() = local_hashes;
        }
        Ok(res)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_update_check(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    manual: bool,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("update_check", json!({"manual": manual})))
        .await
        .map_err(|e| e.to_string())?
}

// The WebView supplies only the form the user filled in. Device details come from the host and
// are read only for an explicit preview, or for a send where the user left "attach" ticked.
#[tauri::command]
async fn feedback(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    action: String,
    form: Option<Value>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let hardware = |wanted: bool| {
            if !wanted {
                return Value::Null;
            }
            let index = st.monitor_index.lock().map(|i| *i).unwrap_or(1);
            sc.telemetry.hardware(index)
        };
        match action.as_str() {
            "status" => sc.call_timeout("feedback_status", json!({}), Duration::from_secs(10)),
            "preview" => sc.call("feedback_preview", json!({ "hardware": hardware(true) })),
            "send" => {
                let form = form.unwrap_or(Value::Null);
                let wanted = form["include_device"] == true;
                sc.call_timeout(
                    "feedback_send",
                    json!({ "form": form, "hardware": hardware(wanted) }),
                    Duration::from_secs(10),
                )
            }
            _ => Err("Unknown feedback action".into()),
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_self_comparison(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_self_comparison", json!({})))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_statistics(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    filters: Value,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_statistics", filters))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_weeklies(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_weeklies", json!({})))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_players(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_players", json!({})))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_save_player_note(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    player: String,
    note: String,
    handle: Option<String>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        sc.call(
            "save_player_note",
            json!({ "player": player, "note": note, "handle": handle.unwrap_or_default() }),
        )
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_dump_replay_data(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("dump_replay_data", json!({})))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_full_analysis(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    action: String,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("full_analysis", json!({ "action": action })))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_game_chat(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    hash: String,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_game_chat", json!({ "hash": hash })))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_monitor_status(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_monitor_status", json!({})))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn show_replay_file_overlay(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    path: String,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let event = sc.call("get_overlay_event_by_file", json!({ "path": path }))?;
        let hash = event
            .get("hash")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        render_event_on_overlay(&app, &st, event, &hash, None)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_settings(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let res = sc.call("get_settings", json!({}))?;
        st.apply_settings_json(&res);
        Ok(res)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_save_settings(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    patch: Value,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    let touches_hotkeys = patch
        .as_object()
        .map(|o| HOTKEY_KEYS.iter().any(|k| o.contains_key(*k)))
        .unwrap_or(false);
    tauri::async_runtime::spawn_blocking(move || {
        if touches_hotkeys {
            validate_hotkey_patch(&st, &patch)?;
        }
        let refresh_device = patch["telemetry_device"] == true || patch.get("monitor").is_some();
        let update_language = patch.get("language").is_some();
        let answered = patch["telemetry_asked"] == true;
        let res = sc.call("save_settings", patch)?;
        if answered {
            sc.telemetry.prompt_open.store(false, Ordering::Release);
        }
        st.apply_settings_json(&res);
        if update_language {
            if let Some(tray) = app.try_state::<TrayItems>() {
                for (item, label) in tray.items.iter().zip(tray_labels(res["language"] == "zh")) {
                    let _ = item.set_text(label);
                }
            }
        }
        if refresh_device {
            refresh_hardware(&st, &sc);
        }

        if touches_hotkeys {
            register_all_hotkeys(&app, &st, &sc);
        }

        // Live-sync overlay appearance if overlay window exists
        if let Some(win) = app.get_webview_window("overlay") {
            let op = *st.opacity.lock().unwrap();
            let ct = *st.click_through.lock().unwrap();
            let init_str = serde_json::to_string(&st.build_init_payload()).unwrap_or_default();
            let _ = win.eval(&format!(
                "if (window.cxlUpdateConfig) {{ window.cxlUpdateConfig({init_str}); }} \
                 else if (window.setOverlayOpacity) {{ window.setOverlayOpacity({op}); }}"
            ));
            if *st.visible.lock().unwrap() {
                let rect = current_overlay_rect(&st);
                let _ = overlay_win::show_overlay_no_activate(&win, rect, ct);
            } else {
                let _ = overlay_win::configure_overlay_window(&win, ct);
            }
        }
        push_overlay_state_to_main(&app, &st);
        Ok(res)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_reset_settings(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let res = sc.call("reset_settings", json!({}))?;
        st.apply_settings_json(&res);
        refresh_hardware(&st, &sc);
        let statuses = register_all_hotkeys(&app, &st, &sc);
        if let Some(win) = app.get_webview_window("overlay") {
            let init_str = serde_json::to_string(&st.build_init_payload()).unwrap_or_default();
            let ct = *st.click_through.lock().unwrap();
            let _ = win.eval(&format!(
                "if (window.cxlUpdateConfig) {{ window.cxlUpdateConfig({init_str}); }}"
            ));
            if *st.visible.lock().unwrap() {
                let rect = current_overlay_rect(&st);
                let _ = overlay_win::show_overlay_no_activate(&win, rect, ct);
            } else {
                let _ = overlay_win::configure_overlay_window(&win, ct);
            }
        }
        push_overlay_state_to_main(&app, &st);
        Ok(json!({ "settings": res, "hotkey_statuses": statuses }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn apply_hotkeys(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Vec<Value>, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || Ok(register_all_hotkeys(&app, &st, &sc)))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
fn set_hotkey_recording(state: tauri::State<'_, Arc<OverlayState>>, active: bool) {
    state.recording_hotkey.store(active, Ordering::SeqCst);
}

#[tauri::command]
fn get_hotkey_statuses(state: tauri::State<'_, Arc<OverlayState>>) -> Vec<Value> {
    state.hotkey_statuses.lock().unwrap().clone()
}

#[tauri::command]
async fn trigger_hotkey_action(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    action: String,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || execute_hotkey_action(&app, &st, &sc, &action))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn reset_overlay_window(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        st.auto_hide_gen.fetch_add(1, Ordering::SeqCst);
        if let Some(win) = app.get_webview_window("overlay") {
            let _ = overlay_win::hide_overlay(&win);
            let _ = win.destroy();
        }
        *st.visible.lock().unwrap() = false;
        *st.pending_payload.lock().unwrap() = None;
        push_overlay_state_to_main(&app, &st);
        Ok(json!({ "reset": true }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn pick_folder(title: String, initial_dir: Option<String>) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        os_dialogs::pick_folder(&title, initial_dir.as_deref())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn pick_replay_file(title: String, initial_dir: Option<String>) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        os_dialogs::pick_replay_file(&title, initial_dir.as_deref())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn manual_parse_replay(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    path: String,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let parsed = sc.call("manual_parse_replay", json!({ "path": path, "save_json": true }))?;
        let saved_json = parsed.get("saved_json").cloned().unwrap_or(Value::Null);
        if let Some(event) = parsed.get("event").cloned() {
            let hash = event.get("hash").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let map_name = event.get("map_name").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let result = event.get("result").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let _ = render_event_on_overlay(&app, &st, event, &hash, None);
            return Ok(json!({
                "ok": true,
                "saved_json": saved_json,
                "map_name": map_name,
                "result": result,
            }));
        }
        Err("Failed to parse replay".to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn create_desktop_shortcut(dest_dir: Option<String>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let path = os_dialogs::create_desktop_shortcut(dest_dir.as_deref().map(std::path::Path::new))?;
        Ok(json!({ "path": path }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_start_with_windows(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    enabled: bool,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let (target, disabled_legacy) = os_dialogs::set_start_with_windows(enabled)?;
        let saved = sc.call("save_settings", json!({ "start_with_windows": enabled }))?;
        st.apply_settings_json(&saved);
        Ok(json!({ "enabled": enabled, "target": target, "disabled_legacy": disabled_legacy }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_diagnostics(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let dir = sidecar::dev_data_dir();
        let logs = sidecar::log_dir();
        let read_tail = |fname: &str, max_lines: usize| -> String {
            let p = logs.join(fname);
            match std::fs::read_to_string(&p) {
                Ok(txt) => {
                    let lines: Vec<&str> = txt.lines().collect();
                    let start = lines.len().saturating_sub(max_lines);
                    lines[start..].join("\n")
                }
                Err(_) => String::new(),
            }
        };
        let mon_status = sc.call("get_monitor_status", json!({})).unwrap_or(Value::Null);
        Ok(json!({
            "pid": std::process::id(),
            "sidecar_pid": sc.sidecar_pid(),
            "data_dir": dir.display().to_string(),
            "log_dir": logs.display().to_string(),
            "screenshot_folder": st.screenshot_folder.lock().unwrap().display().to_string(),
            "overlay_visible": *st.visible.lock().unwrap(),
            "overlay_click_through": *st.click_through.lock().unwrap(),
            "overlay_opacity": *st.opacity.lock().unwrap(),
            "monitors": overlay_win::enumerate_monitors(),
            "hotkey_statuses": st.hotkey_statuses.lock().unwrap().clone(),
            "monitor_status": mon_status,
            "logs": {
                "Logs.txt": read_tail("Logs.txt", 80),
                "sidecar_stderr.log": read_tail("sidecar_stderr.log", 60),
                "sidecar_crash.log": read_tail("sidecar_crash.log", 40),
                "crash_trace.txt": read_tail("crash_trace.txt", 40),
            }
        }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_get_overlay_event(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    hash: String,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("get_overlay_event", json!({ "hash": hash })))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sidecar_read_replay_factors(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    path: String,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || sc.call("read_replay_factors", json!({ "path": path })))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
fn set_selected_replay(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    hash: String,
) {
    *state.selected_hash.lock().unwrap() = Some(hash.clone());
    state.prefer_auto.store(false, Ordering::SeqCst);
    // Prioritize this game in the background kill-backfill queue (non-blocking)
    let sc = Arc::clone(sidecar_mgr.inner());
    std::thread::Builder::new()
        .name("prioritize-replay".to_string())
        .spawn(move || {
            let _ = sc.call("prioritize_replay_analysis", json!({ "hash": hash }));
        })
        .ok();
}

#[tauri::command]
fn overlay_frame_ready(state: tauri::State<'_, Arc<OverlayState>>, seq: u64) {
    let mut guard = state.frame_ready_seq.lock().unwrap();
    if seq > *guard {
        *guard = seq;
    }
    state.frame_ready_cv.notify_all();
}

#[tauri::command]
fn switch_overlay_replay(state: tauri::State<'_, Arc<OverlayState>>, hash: String) -> Result<Value, String> {
    *state.selected_hash.lock().unwrap() = Some(hash.clone());
    state.prefer_auto.store(false, Ordering::SeqCst);
    if !*state.visible.lock().unwrap() {
        return Ok(json!({ "queued": false, "visible": false }));
    }
    let seq = state.render_seq.fetch_add(1, Ordering::SeqCst) + 1;
    *state.latest_switch_req.lock().unwrap() = Some((seq, hash));
    state.switch_cv.notify_one();
    Ok(json!({ "queued": true, "seq": seq }))
}

#[tauri::command]
async fn show_replay_ally_summary(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    hash: String,
) -> Result<(), String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let result = sc.call("get_replay_ally_summary", json!({ "hash": hash }))?;
        let data = result.get("data").filter(|v| v.is_object()).ok_or_else(|| {
            result.get("reason").and_then(Value::as_str).unwrap_or("unavailable").to_owned()
        })?;
        show_ally_summary(&app, &st, data)
    })
    .await
    .map_err(|e| e.to_string())?
}

// The same card for a row of the Players page.
#[tauri::command]
async fn show_player_ally_summary(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    name: String,
    handle: Option<String>,
) -> Result<(), String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let result = sc.call("get_player_ally_summary", json!({ "name": name, "handle": handle }))?;
        let data = result.get("data").filter(|v| v.is_object()).ok_or_else(|| {
            result.get("reason").and_then(Value::as_str).unwrap_or("unavailable").to_owned()
        })?;
        show_ally_summary(&app, &st, data)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn show_replay_overlay(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    hash: String,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    let sc = Arc::clone(sidecar_mgr.inner());
    *st.selected_hash.lock().unwrap() = Some(hash.clone());
    st.prefer_auto.store(false, Ordering::SeqCst);
    tauri::async_runtime::spawn_blocking(move || {
        toggle_overlay_for_hash(&app, &st, &sc, Some(hash))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_show(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    click_through: Option<bool>,
    opacity: Option<f64>,
) -> Result<overlay_win::OverlayInspect, String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        let ct = match click_through {
            Some(v) => {
                *st.click_through.lock().unwrap() = v;
                v
            }
            None => *st.click_through.lock().unwrap(),
        };
        if let Some(op) = opacity {
            let clamped = op.clamp(0.3, 1.0);
            *st.opacity.lock().unwrap() = clamped;
            let _ = win.eval(&format!("window.setOverlayOpacity && window.setOverlayOpacity({clamped});"));
        }
        let rect = current_overlay_rect(&st);
        overlay_win::show_overlay_no_activate(&win, rect, ct)?;
        *st.visible.lock().unwrap() = true;
        push_overlay_state_to_main(&app, &st);
        overlay_win::inspect_overlay(&win)
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Sent by the overlay page while it is interactive: the panels it currently shows.
#[tauri::command]
async fn overlay_set_hit_rects(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    rects: Vec<[f64; 4]>,
) -> Result<(), String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        // Checked here as well: a late message must not outline a click-through window.
        if *st.click_through.lock().unwrap() {
            return overlay_win::set_overlay_region(&win, &[]);
        }
        let rects: Vec<[i32; 4]> = rects
            .iter()
            .take(64)
            .filter(|r| r.iter().all(|v| v.is_finite()))
            .map(|r| r.map(|v| v.clamp(-32768.0, 32767.0) as i32))
            .filter(|r| r[2] > r[0] && r[3] > r[1])
            .collect();
        overlay_win::set_overlay_region(&win, &rects)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_hide(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
) -> Result<(), String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || hide_overlay_clean(&app, &st))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_set_click_through(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    enabled: bool,
) -> Result<overlay_win::OverlayInspect, String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        *st.click_through.lock().unwrap() = enabled;
        overlay_win::configure_overlay_window(&win, enabled)?;
        let _ = win.eval(&format!("window.setOverlayModeLabel && window.setOverlayModeLabel({enabled});"));
        push_overlay_state_to_main(&app, &st);
        overlay_win::inspect_overlay(&win)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn overlay_set_opacity(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    opacity: f64,
) -> Result<f64, String> {
    let clamped = opacity.clamp(0.3, 1.0);
    *state.opacity.lock().unwrap() = clamped;
    if let Some(win) = app.get_webview_window("overlay") {
        let _ = win.emit("overlay:opacity", clamped);
        let _ = win.eval(&format!("window.setOverlayOpacity && window.setOverlayOpacity({clamped});"));
    }
    push_overlay_state_to_main(&app, &state);
    Ok(clamped)
}

#[tauri::command]
fn overlay_set_scale(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    auto: bool,
    scale: u32,
) -> Result<Value, String> {
    let clamped = scale.clamp(70, 200);
    *state.overlay_scale_auto.lock().unwrap() = auto;
    *state.overlay_scale.lock().unwrap() = clamped;
    let eff = if auto { 1.0 } else { (clamped as f64) / 100.0 };
    if let Some(win) = app.get_webview_window("overlay") {
        let _ = win.eval(&format!("window.setOverlayScale && window.setOverlayScale({eff:.4});"));
    }
    Ok(json!({ "auto": auto, "scale": clamped, "effective": eff }))
}

#[tauri::command]
async fn overlay_set_zoom(app: AppHandle, factor: f64) -> Result<f64, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        let clamped = factor.clamp(0.5, 2.5);
        overlay_win::set_webview_zoom(&win, clamped)?;
        Ok(clamped)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_inspect(app: AppHandle) -> Result<overlay_win::OverlayInspect, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        overlay_win::inspect_overlay(&win)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_hit_test(app: AppHandle, x: i32, y: i32) -> Result<overlay_win::HitTestSample, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        overlay_win::hit_test_point(&win, x, y)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_screenshot(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
    dest_path: String,
) -> Result<usize, String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let win = ensure_overlay_window(&app, "assets/overlay.html")?;
        snap_overlay_opaque_before_capture(&win, &st);
        overlay_win::capture_overlay_png_cdp(&win, &PathBuf::from(dest_path))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn overlay_screenshot_auto(
    app: AppHandle,
    state: tauri::State<'_, Arc<OverlayState>>,
) -> Result<Value, String> {
    let st = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let win = app
            .get_webview_window("overlay")
            .ok_or_else(|| "Overlay window not initialized yet".to_string())?;
        snap_overlay_opaque_before_capture(&win, &st);
        let dir = st.screenshot_folder.lock().unwrap().clone();
        std::fs::create_dir_all(&dir).map_err(|e| format!("mkdir screenshots failed: {e}"))?;
        let ts = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let file = dir.join(format!("overlay_{ts}.png"));
        let bytes = overlay_win::capture_overlay_png_cdp(&win, &file)?;
        Ok(json!({
            "path": file.display().to_string(),
            "bytes": bytes,
        }))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn main_screenshot_cdp(app: AppHandle, dest_path: String) -> Result<usize, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let win = app
            .get_webview_window("main")
            .ok_or_else(|| "Main window not found".to_string())?;
        overlay_win::capture_overlay_png_cdp(&win, &PathBuf::from(dest_path))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn reveal_in_explorer(path: String) -> Result<(), String> {
    sidecar::reveal_file_in_explorer(&path)
}

// The button on the error screen: sends the last engine error once, whatever the setting says.
#[tauri::command]
async fn send_error_report(
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) -> Result<Value, String> {
    let sc = Arc::clone(sidecar_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        sc.call_timeout("error_report_send", json!({}), Duration::from_secs(12))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn open_log_folder() -> Result<(), String> {
    let logs = sidecar::log_dir().join("Logs.txt");
    if !logs.is_file() {
        sidecar::append_startup_log("logs.opened");
    }
    sidecar::reveal_file_in_explorer(&logs.display().to_string())
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    sidecar::open_url_external(&url)
}

fn dismiss_upload_prompt(app: &AppHandle, sc: &sidecar::SidecarManager) {
    if sc.telemetry.prompt_open.swap(false, Ordering::AcqRel) {
        let patch = json!({
            "telemetry_asked": true, "telemetry_device": false, "telemetry_matches": false,
        });
        let _ = sc.call_timeout("save_settings", patch, Duration::from_secs(3));
        let _ = app.emit("telemetry:declined", ());
    }
}

// Window close, tray and page commands can run on the WebView's event thread.
// Keep that thread responsive while Python flushes outstanding replay batches.
fn request_app_exit(app: &AppHandle, manager: &Arc<sidecar::SidecarManager>) {
    let app = app.clone();
    let manager = Arc::clone(manager);
    tauri::async_runtime::spawn_blocking(move || {
        dismiss_upload_prompt(&app, &manager);
        if manager.shutdown() {
            app.exit(0);
        }
    });
}

#[tauri::command]
fn quit_app(
    app: AppHandle,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
) {
    request_app_exit(&app, sidecar_mgr.inner());
}

#[tauri::command]
fn mark_first_frame(
    state: tauri::State<'_, Arc<OverlayState>>,
    sidecar_mgr: tauri::State<'_, Arc<sidecar::SidecarManager>>,
    games_count: usize,
    dom_ms: f64,
    first_frame_ms: f64,
) {
    // By this point the WebView has loaded the settings and the first games snapshot.
    if first_frame_ms.is_finite() && first_frame_ms >= 0.0 {
        let _ = sidecar_mgr.telemetry.first_frame.set(first_frame_ms.round() as u64);
        refresh_hardware(state.inner(), sidecar_mgr.inner());
    }
    sidecar::append_startup_log(&format!(
        "ui.first_frame games={} dom_ms={:.1} first_frame_ms={:.1}",
        games_count, dom_ms, first_frame_ms
    ));
}

#[tauri::command]
fn overlay_take_pending_ally(state: tauri::State<'_, Arc<OverlayState>>) -> Option<Value> {
    state.pending_ally.lock().unwrap().take()
}

#[tauri::command]
fn overlay_take_pending(state: tauri::State<'_, Arc<OverlayState>>) -> Option<Value> {
    state.pending_payload.lock().unwrap().clone()
}

#[tauri::command]
fn proto_report_click(state: tauri::State<'_, Arc<OverlayState>>, count: u32) -> u32 {
    state.proto_clicks.store(count, Ordering::SeqCst);
    count
}

#[derive(Deserialize)]
struct RpcReq {
    id: Option<u64>,
    method: String,
    #[serde(default)]
    params: Value,
}

#[derive(Serialize)]
struct RpcResp {
    id: Option<u64>,
    ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<String>,
}

fn spawn_gate_c_rpc_loop(app: AppHandle, state: Arc<OverlayState>) {
    std::thread::spawn(move || {
        let stdin = std::io::stdin();
        let mut stdout = std::io::stdout();
        let ready = json!({
            "event": "ready",
            "pid": std::process::id(),
            "monitors": overlay_win::enumerate_monitors(),
        });
        let _ = writeln!(stdout, "{ready}");
        let _ = stdout.flush();

        for line in stdin.lock().lines() {
            let Ok(text) = line else { break };
            let trimmed = text.trim();
            if trimmed.is_empty() {
                continue;
            }
            let req: RpcReq = match serde_json::from_str(trimmed) {
                Ok(r) => r,
                Err(e) => {
                    let resp = RpcResp {
                        id: None,
                        ok: false,
                        result: None,
                        error: Some(format!("JSON parse error: {e}")),
                    };
                    let _ = writeln!(stdout, "{}", serde_json::to_string(&resp).unwrap());
                    let _ = stdout.flush();
                    continue;
                }
            };

            let req_id = req.id;
            let outcome: Result<Value, String> = (|| match req.method.as_str() {
                "monitors" => Ok(serde_json::to_value(overlay_win::enumerate_monitors()).unwrap()),
                "foreground" => {
                    let (hwnd, title) = overlay_win::current_foreground();
                    Ok(json!({ "hwnd": hwnd, "title": title }))
                }
                "show" => {
                    let ct = req.params.get("click_through").and_then(|v| v.as_bool()).unwrap_or(true);
                    let op = req.params.get("opacity").and_then(|v| v.as_f64()).unwrap_or(0.78);
                    if let Some(wr) = req.params.get("width_ratio").and_then(|v| v.as_f64()) {
                        *state.width_ratio.lock().unwrap() = wr;
                    }
                    if let Some(hr) = req.params.get("height_ratio").and_then(|v| v.as_f64()) {
                        *state.height_ratio.lock().unwrap() = hr;
                    }
                    let win = ensure_overlay_window(&app, "overlay_proto.html")?;
                    *state.click_through.lock().unwrap() = ct;
                    *state.opacity.lock().unwrap() = op;
                    let _ = win.eval(&format!("window.setOverlayOpacity && window.setOverlayOpacity({op});"));
                    let _ = win.eval(&format!("window.setOverlayModeLabel && window.setOverlayModeLabel({ct});"));
                    let rect = current_overlay_rect(&state);
                    overlay_win::show_overlay_no_activate(&win, rect, ct)?;
                    *state.visible.lock().unwrap() = true;
                    Ok(serde_json::to_value(overlay_win::inspect_overlay(&win)?).unwrap())
                }
                "hide" => {
                    if let Some(win) = app.get_webview_window("overlay") {
                        overlay_win::hide_overlay(&win)?;
                    }
                    *state.visible.lock().unwrap() = false;
                    Ok(json!({ "hidden": true }))
                }
                "set_click_through" => {
                    let enabled = req.params.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
                    let win = ensure_overlay_window(&app, "overlay_proto.html")?;
                    *state.click_through.lock().unwrap() = enabled;
                    overlay_win::configure_overlay_window(&win, enabled)?;
                    let _ = win.eval(&format!("window.setOverlayModeLabel && window.setOverlayModeLabel({enabled});"));
                    Ok(serde_json::to_value(overlay_win::inspect_overlay(&win)?).unwrap())
                }
                "set_opacity" => {
                    let op = req.params.get("opacity").and_then(|v| v.as_f64()).unwrap_or(0.78).clamp(0.3, 1.0);
                    *state.opacity.lock().unwrap() = op;
                    if let Some(win) = app.get_webview_window("overlay") {
                        let _ = win.eval(&format!("window.setOverlayOpacity && window.setOverlayOpacity({op});"));
                    }
                    Ok(json!({ "opacity": op }))
                }
                "set_zoom" => {
                    let factor = req.params.get("factor").and_then(|v| v.as_f64()).unwrap_or(1.0);
                    let win = ensure_overlay_window(&app, "overlay_proto.html")?;
                    overlay_win::set_webview_zoom(&win, factor)?;
                    Ok(json!({ "factor": factor }))
                }
                "inspect" => {
                    let win = ensure_overlay_window(&app, "overlay_proto.html")?;
                    Ok(serde_json::to_value(overlay_win::inspect_overlay(&win)?).unwrap())
                }
                "hit_test" => {
                    let x = req.params.get("x").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                    let y = req.params.get("y").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                    let win = ensure_overlay_window(&app, "overlay_proto.html")?;
                    Ok(serde_json::to_value(overlay_win::hit_test_point(&win, x, y)?).unwrap())
                }
                "screenshot" => {
                    let path = req.params.get("path").and_then(|v| v.as_str()).ok_or("missing path")?;
                    let win = ensure_overlay_window(&app, "overlay_proto.html")?;
                    let bytes = overlay_win::capture_overlay_png_cdp(&win, &PathBuf::from(path))?;
                    Ok(json!({ "path": path, "bytes": bytes }))
                }
                "proto_clicks" => Ok(json!({ "clicks": state.proto_clicks.load(Ordering::SeqCst) })),
                "compute_rect" => {
                    let mon = overlay_win::MonitorDesc {
                        index: 1,
                        name: req.params.get("name").and_then(|v| v.as_str()).unwrap_or("SIM").into(),
                        primary: false,
                        x: req.params.get("x").and_then(|v| v.as_i64()).unwrap_or(0) as i32,
                        y: req.params.get("y").and_then(|v| v.as_i64()).unwrap_or(0) as i32,
                        width: req.params.get("width").and_then(|v| v.as_i64()).unwrap_or(1920) as i32,
                        height: req.params.get("height").and_then(|v| v.as_i64()).unwrap_or(1080) as i32,
                        work_x: 0,
                        work_y: 0,
                        work_width: 0,
                        work_height: 0,
                        dpi_x: req.params.get("dpi").and_then(|v| v.as_u64()).unwrap_or(96) as u32,
                        dpi_y: req.params.get("dpi").and_then(|v| v.as_u64()).unwrap_or(96) as u32,
                        scale_percent: req.params.get("scale").and_then(|v| v.as_u64()).unwrap_or(100) as u32,
                    };
                    let wr = req.params.get("width_ratio").and_then(|v| v.as_f64()).unwrap_or(0.72);
                    let hr = req.params.get("height_ratio").and_then(|v| v.as_f64()).unwrap_or(1.0);
                    let ro = req.params.get("right_offset").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                    let to = req.params.get("top_offset").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
                    let (rx, ry, rw, rh) = overlay_win::compute_overlay_rect(&mon, wr, hr, ro, to);
                    Ok(json!({ "rect": [rx, ry, rw, rh] }))
                }
                "quit" => {
                    let resp = RpcResp {
                        id: req_id,
                        ok: true,
                        result: Some(json!({ "bye": true })),
                        error: None,
                    };
                    let _ = writeln!(stdout, "{}", serde_json::to_string(&resp).unwrap());
                    let _ = stdout.flush();
                    app.exit(0);
                    return Ok(json!({ "bye": true }));
                }
                other => Err(format!("Unknown Gate C RPC method: {other}")),
            })();

            let resp = match outcome {
                Ok(val) => RpcResp {
                    id: req_id,
                    ok: true,
                    result: Some(val),
                    error: None,
                },
                Err(err) => RpcResp {
                    id: req_id,
                    ok: false,
                    result: None,
                    error: Some(err),
                },
            };
            let _ = writeln!(stdout, "{}", serde_json::to_string(&resp).unwrap());
            let _ = stdout.flush();
        }
        app.exit(0);
    });
}

struct TrayItems {
    items: [MenuItem<tauri::Wry>; 3],
}

fn tray_labels(zh: bool) -> [&'static str; 3] {
    if zh {
        ["显示主窗口", "显示/隐藏叠加层", "退出"]
    } else {
        ["Show", "Toggle Overlay", "Quit"]
    }
}

fn setup_tray(app: &AppHandle, state: Arc<OverlayState>, sidecar_mgr: Arc<sidecar::SidecarManager>) -> Result<(), String> {
    let [show, toggle, quit] = tray_labels(*state.language.lock().unwrap() == "zh");
    let show_item = MenuItem::with_id(app, "tray_show", show, true, None::<&str>)
        .map_err(|e| e.to_string())?;
    let toggle_item = MenuItem::with_id(app, "tray_overlay", toggle, true, None::<&str>)
        .map_err(|e| e.to_string())?;
    let quit_item = MenuItem::with_id(app, "tray_quit", quit, true, None::<&str>)
        .map_err(|e| e.to_string())?;
    let menu = Menu::with_items(app, &[&show_item, &toggle_item, &quit_item])
        .map_err(|e| e.to_string())?;

    let mut tray_builder = TrayIconBuilder::with_id("cxl_coop_tray")
        .menu(&menu)
        .tooltip("CXL Coop Analyzer · 2026.12.26.2");
    if let Some(icon) = app.default_window_icon() {
        tray_builder = tray_builder.icon(icon.clone());
    }

    let state_menu = Arc::clone(&state);
    let sidecar_menu = Arc::clone(&sidecar_mgr);
    tray_builder
        .on_menu_event(move |app_h, ev| match ev.id.as_ref() {
            "tray_show" => {
                if let Some(w) = app_h.get_webview_window("main") {
                    let _ = w.show();
                    let _ = w.unminimize();
                    let _ = w.set_focus();
                }
            }
            "tray_overlay" => {
                let app_c = app_h.clone();
                let st_c = Arc::clone(&state_menu);
                let sc_c = Arc::clone(&sidecar_menu);
                std::thread::spawn(move || {
                    let _ = toggle_overlay_for_hash(&app_c, &st_c, &sc_c, None);
                });
            }
            "tray_quit" => request_app_exit(app_h, &sidecar_menu),
            _ => {}
        })
        .on_tray_icon_event(|tray, ev| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = ev
            {
                let app_h = tray.app_handle();
                if let Some(w) = app_h.get_webview_window("main") {
                    let _ = w.show();
                    let _ = w.unminimize();
                    let _ = w.set_focus();
                }
            }
        })
        .build(app)
        .map_err(|e| e.to_string())?;

    app.manage(TrayItems { items: [show_item, toggle_item, quit_item] });
    Ok(())
}

fn normalize_shortcut_to_tauri(display: &str) -> Result<String, String> {
    let trimmed = display.trim();
    if trimmed.is_empty() {
        return Err("empty shortcut".to_string());
    }
    let mut parts: Vec<String> = Vec::new();
    let raw_tokens: Vec<&str> = if trimmed.ends_with("++") {
        let prefix = &trimmed[..trimmed.len() - 1];
        let mut t: Vec<&str> = prefix.split('+').filter(|s| !s.is_empty()).collect();
        t.push("+");
        t
    } else {
        trimmed.split('+').map(|s| s.trim()).filter(|s| !s.is_empty()).collect()
    };

    if raw_tokens.is_empty() {
        return Err("empty shortcut".to_string());
    }

    let mut has_main_key = false;
    for (idx, tok) in raw_tokens.iter().enumerate() {
        let low = tok.to_ascii_lowercase();
        let is_last = idx + 1 == raw_tokens.len();
        if !is_last {
            match low.as_str() {
                "ctrl" | "control" => parts.push("Control".to_string()),
                "shift" => parts.push("Shift".to_string()),
                "alt" | "option" => parts.push("Alt".to_string()),
                "win" | "meta" | "super" | "cmd" | "command" => parts.push("Super".to_string()),
                _ => return Err(format!("Unsupported modifier: {tok}")),
            }
            continue;
        }
        has_main_key = true;
        let mapped = match low.as_str() {
            "\\" | "backslash" => "Backslash".to_string(),
            "/" | "slash" => "Slash".to_string(),
            "-" | "minus" => "Minus".to_string(),
            "=" | "equal" => "Equal".to_string(),
            "+" | "plus" => "NumpadAdd".to_string(),
            "*" | "multiply" => "NumpadMultiply".to_string(),
            "[" | "bracketleft" => "BracketLeft".to_string(),
            "]" | "bracketright" => "BracketRight".to_string(),
            ";" | "semicolon" => "Semicolon".to_string(),
            "'" | "quote" => "Quote".to_string(),
            "," | "comma" => "Comma".to_string(),
            "." | "period" => "Period".to_string(),
            "`" | "backquote" => "Backquote".to_string(),
            "space" | " " => "Space".to_string(),
            "tab" => "Tab".to_string(),
            "enter" | "return" => "Enter".to_string(),
            "esc" | "escape" => "Escape".to_string(),
            "backspace" => "Backspace".to_string(),
            "del" | "delete" => "Delete".to_string(),
            "ins" | "insert" => "Insert".to_string(),
            "home" => "Home".to_string(),
            "end" => "End".to_string(),
            "pgup" | "pageup" => "PageUp".to_string(),
            "pgdown" | "pagedown" => "PageDown".to_string(),
            "up" | "arrowup" => "ArrowUp".to_string(),
            "down" | "arrowdown" => "ArrowDown".to_string(),
            "left" | "arrowleft" => "ArrowLeft".to_string(),
            "right" | "arrowright" => "ArrowRight".to_string(),
            "numpadadd" => "NumpadAdd".to_string(),
            "numpadsubtract" => "NumpadSubtract".to_string(),
            "numpadmultiply" => "NumpadMultiply".to_string(),
            "numpaddivide" => "NumpadDivide".to_string(),
            "numpaddecimal" => "NumpadDecimal".to_string(),
            s if s.starts_with("numpad") && s.len() == 7 && s.as_bytes()[6].is_ascii_digit() => {
                format!("Numpad{}", &s[6..])
            }
            s if s.starts_with('f') && s[1..].parse::<u8>().map(|n| (1..=24).contains(&n)).unwrap_or(false) => {
                s.to_ascii_uppercase()
            }
            s if s.len() == 1 && s.as_bytes()[0].is_ascii_alphabetic() => {
                format!("Key{}", s.to_ascii_uppercase())
            }
            s if s.len() == 1 && s.as_bytes()[0].is_ascii_digit() => {
                format!("Digit{s}")
            }
            s if s.starts_with("key") && s.len() == 4 && s.as_bytes()[3].is_ascii_alphabetic() => {
                format!("Key{}", s[3..].to_ascii_uppercase())
            }
            s if s.starts_with("digit") && s.len() == 6 && s.as_bytes()[5].is_ascii_digit() => {
                format!("Digit{}", &s[5..])
            }
            _ => return Err(format!("Unsupported key: {tok}")),
        };
        parts.push(mapped);
    }

    if !has_main_key {
        return Err("Missing key".to_string());
    }
    // Canonical order also makes aliases and reordered modifiers collide.
    let key = parts.pop().unwrap();
    parts.sort();
    parts.dedup();
    parts.push(key);
    Ok(parts.join("+"))
}

fn validate_hotkey_patch(state: &OverlayState, patch: &Value) -> Result<(), String> {
    let mut proposed = state.hotkeys.lock().unwrap().clone();
    for action in HOTKEY_KEYS {
        if let Some(value) = patch.get(action) {
            proposed.insert(action.into(), value.as_str().map(str::to_owned));
        }
    }
    for action in HOTKEY_KEYS {
        let Some(display) = patch.get(action).and_then(Value::as_str) else { continue };
        if display.trim().is_empty() {
            continue;
        }
        let spec = normalize_shortcut_to_tauri(display).map_err(|_| "invalid_shortcut".to_string())?;
        for (other, configured) in &proposed {
            if other != action
                && configured.as_deref().and_then(|s| normalize_shortcut_to_tauri(s).ok()).as_ref() == Some(&spec)
            {
                return Err(format!("duplicate:{other}"));
            }
        }
    }
    Ok(())
}

fn execute_hotkey_action(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    sidecar_mgr: &sidecar::SidecarManager,
    action: &str,
) -> Result<Value, String> {
    match action {
        "hotkey_show/hide" => toggle_overlay_for_hash(app, state, sidecar_mgr, None),
        "hotkey_show" => {
            let target = shortcut_target(state)
                .or_else(|| state.current_hash.lock().unwrap().clone())
                .or_else(|| state.ordered_local_hashes.lock().unwrap().first().cloned());
            let hash = target.ok_or_else(|| "No replay available to display".to_string())?;
            render_and_show_replay_overlay(app, state, sidecar_mgr, &hash)
        }
        "hotkey_hide" => {
            hide_overlay_clean(app, state)?;
            Ok(json!({ "visible": false }))
        }
        "hotkey_newer" | "hotkey_older" => {
            let list = state.ordered_local_hashes.lock().unwrap().clone();
            if list.is_empty() {
                return Err("No local replays loaded".to_string());
            }
            let cur = state
                .current_hash
                .lock()
                .unwrap()
                .clone()
                .or_else(|| state.selected_hash.lock().unwrap().clone());
            let cur_idx = cur.as_deref().and_then(|h| list.iter().position(|x| x == h)).unwrap_or(0);
            let next_idx = if action == "hotkey_newer" {
                cur_idx.saturating_sub(1)
            } else {
                (cur_idx + 1).min(list.len() - 1)
            };
            let target_hash = list[next_idx].clone();
            *state.selected_hash.lock().unwrap() = Some(target_hash.clone());
            state.prefer_auto.store(false, Ordering::SeqCst);
            render_and_show_replay_overlay(app, state, sidecar_mgr, &target_hash)
        }
        "hotkey_winrates" => {
            let res = sidecar_mgr.call("get_last_player_winrates", json!({}))
                .unwrap_or_else(|_| json!({"reason": "engine_unavailable"}));
            if let Some(data) = res.get("data").filter(|d| d.is_object()) {
                show_ally_summary(app, state, data)?;
                let first = data.get("n").and_then(Value::as_u64) == Some(0);
                return Ok(json!({ "shown": true, "reason": if first { "no_history" } else { "ok" } }));
            }
            let reason = res.get("reason").and_then(Value::as_str).unwrap_or("not_started");
            show_ally_summary(app, state, &json!({ "n": 0, "reason": reason }))?;
            Ok(json!({ "shown": false, "reason": reason }))
        }
        _ => Err(format!("Unknown hotkey action: {action}")),
    }
}

fn register_all_hotkeys(
    app: &AppHandle,
    state: &Arc<OverlayState>,
    sidecar_mgr: &Arc<sidecar::SidecarManager>,
) -> Vec<Value> {
    let _registration = state.registering_hotkeys.lock().unwrap();
    let _ = app.global_shortcut().unregister_all();
    let env_override = std::env::var("CXL_WV2_HOTKEY").ok().map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    let hk_snapshot = state.hotkeys.lock().unwrap().clone();

    let mut statuses: Vec<Value> = Vec::new();
    let mut seen_specs: HashSet<String> = HashSet::new();

    for key in HOTKEY_KEYS {
        let configured = hk_snapshot.get(key).cloned().flatten();
        // In automated QA runs (CXL_WV2_HOTKEY set), map the default Ctrl+\ show/hide binding to the test hotkey
        // so tests never collide with a user's running v35 instance, while still allowing live custom hotkey tests!
        let (effective_display, effective_spec) = if key == "hotkey_show/hide" {
            if let Some(ref ov) = env_override {
                if ov.eq_ignore_ascii_case("disabled") {
                    statuses.push(json!({
                        "action": key,
                        "display": configured,
                        "tauri_spec": null,
                        "registered": false,
                        "error": "disabled by env"
                    }));
                    continue;
                }
                if configured.as_deref() == Some("Ctrl+\\") {
                    (Some(ov.clone()), normalize_shortcut_to_tauri(ov))
                } else if let Some(ref disp) = configured {
                    (Some(disp.clone()), normalize_shortcut_to_tauri(disp))
                } else {
                    (None, Err("unset".to_string()))
                }
            } else if let Some(ref disp) = configured {
                (Some(disp.clone()), normalize_shortcut_to_tauri(disp))
            } else {
                (None, Err("unset".to_string()))
            }
        } else if let Some(ref disp) = configured {
            (Some(disp.clone()), normalize_shortcut_to_tauri(disp))
        } else {
            (None, Err("unset".to_string()))
        };

        let Some(display_txt) = effective_display else {
            statuses.push(json!({
                "action": key,
                "display": null,
                "tauri_spec": null,
                "registered": false,
                "error": null
            }));
            continue;
        };

        let spec = match effective_spec {
            Ok(s) => s,
            Err(e) => {
                statuses.push(json!({
                    "action": key,
                    "display": display_txt,
                    "tauri_spec": null,
                    "registered": false,
                    "error": e
                }));
                continue;
            }
        };

        if !seen_specs.insert(spec.clone()) {
            statuses.push(json!({
                "action": key,
                "display": display_txt,
                "tauri_spec": spec,
                "registered": false,
                "error": "duplicate"
            }));
            continue;
        }

        let action_owned = key.to_string();
        let binding = display_txt.clone();
        let st_cb = Arc::clone(state);
        let sc_cb = Arc::clone(sidecar_mgr);
        match app.global_shortcut().on_shortcut(spec.as_str(), move |app_h, _shortcut, event| {
            if event.state == ShortcutState::Pressed {
                // Windows consumes registered chords before WebView2 can send
                // keydown. Route them to the active recorder, not the action.
                if st_cb.recording_hotkey.swap(false, Ordering::SeqCst) {
                    let _ = app_h.emit("hotkeys:captured", &binding);
                    return;
                }
                let app_clone = app_h.clone();
                let st = Arc::clone(&st_cb);
                let sc = Arc::clone(&sc_cb);
                let act = action_owned.clone();
                std::thread::spawn(move || {
                    if execute_hotkey_action(&app_clone, &st, &sc, &act).is_err() {
                        let _ = app_clone.emit("hotkeys:failed", &act);
                    }
                });
            }
        }) {
            Ok(()) => {
                sidecar::append_startup_log(&format!("hotkey.registered action={key} spec={spec}"));
                statuses.push(json!({
                    "action": key,
                    "display": display_txt,
                    "tauri_spec": spec,
                    "registered": true,
                    "error": null
                }));
            }
            Err(e) => {
                sidecar::append_startup_log(&format!("hotkey.register_failed action={key} spec={spec} err={e}"));
                statuses.push(json!({
                    "action": key,
                    "display": display_txt,
                    "tauri_spec": spec,
                    "registered": false,
                    "error": e.to_string()
                }));
            }
        }
    }

    *state.hotkey_statuses.lock().unwrap() = statuses.clone();
    let _ = app.emit("hotkeys:updated", &statuses);
    statuses
}

fn spawn_qa_rpc_loop(
    app: AppHandle,
    state: Arc<OverlayState>,
    sidecar_mgr: Arc<sidecar::SidecarManager>,
) {
    std::thread::spawn(move || {
        let stdin = std::io::stdin();
        let mut stdout = std::io::stdout();
        let ready = json!({
            "event": "ready",
            "pid": std::process::id(),
            "data_dir": sidecar::dev_data_dir().display().to_string(),
        });
        let _ = writeln!(stdout, "{ready}");
        let _ = stdout.flush();

        for line in stdin.lock().lines() {
            let Ok(text) = line else { break };
            let trimmed = text.trim();
            if trimmed.is_empty() {
                continue;
            }
            let Ok(req) = serde_json::from_str::<RpcReq>(trimmed) else { continue };
            let req_id = req.id;
            let outcome: Result<Value, String> = (|| match req.method.as_str() {
                "info" => Ok(json!({
                    "pid": std::process::id(),
                    "sidecar_pid": sidecar_mgr.sidecar_pid(),
                    "data_dir": sidecar::dev_data_dir().display().to_string(),
                    "hotkey": state.active_hotkey.lock().unwrap().clone(),
                })),
                "tray_labels" => {
                    let tray = app.try_state::<TrayItems>().ok_or("tray unavailable")?;
                    let labels = tray.items.iter().map(|item| item.text())
                        .collect::<Result<Vec<_>, _>>().map_err(|e| e.to_string())?;
                    Ok(json!(labels))
                }
                "eval_main" => {
                    let code = req.params.get("code").and_then(|v| v.as_str()).unwrap_or("");
                    let win = app.get_webview_window("main").ok_or("main window missing")?;
                    win.eval(code).map_err(|e| e.to_string())?;
                    Ok(json!({ "ok": true }))
                }
                "eval_main_json" => {
                    let code = req.params.get("code").and_then(|v| v.as_str()).unwrap_or("null");
                    let win = app.get_webview_window("main").ok_or("main window missing")?;
                    overlay_win::eval_js_json(&win, code)
                }
                "main_screenshot" => {
                    let path = req.params.get("path").and_then(|v| v.as_str()).ok_or("missing path")?;
                    let win = app.get_webview_window("main").ok_or("main window missing")?;
                    let bytes = overlay_win::capture_overlay_png_cdp(&win, &PathBuf::from(path))?;
                    Ok(json!({ "path": path, "bytes": bytes }))
                }
                "toggle_overlay" => {
                    let hash = req.params.get("hash").and_then(|v| v.as_str()).map(|s| s.to_string());
                    toggle_overlay_for_hash(&app, &state, &sidecar_mgr, hash)
                }
                "set_overlay_transitions" => {
                    let mode = req.params.get("mode").and_then(|v| v.as_str()).unwrap_or("always").to_string();
                    *state.overlay_transitions.lock().unwrap() = mode.clone();
                    if let Some(win) = app.get_webview_window("overlay") {
                        let init_str = serde_json::to_string(&state.build_init_payload()).unwrap_or_default();
                        let _ = win.eval(&format!("if (window.cxlUpdateConfig) {{ window.cxlUpdateConfig({init_str}); }}"));
                    }
                    Ok(json!({ "overlay_transitions": mode }))
                }
                "show_overlay_hash" => {
                    let hash = req.params.get("hash").and_then(|v| v.as_str()).ok_or("missing hash")?;
                    let mask = req.params.get("mask_names").and_then(|v| v.as_bool()).unwrap_or(false);
                    let seq = state.render_seq.fetch_add(1, Ordering::SeqCst) + 1;
                    let mut event = sidecar_mgr.call("get_overlay_event", json!({ "hash": hash }))?;
                    if mask {
                        if let Some(obj) = event.as_object_mut() {
                            if obj.contains_key("main") {
                                obj.insert("main".into(), json!("测试甲"));
                            }
                            if obj.contains_key("ally") {
                                obj.insert("ally".into(), json!("测试乙"));
                            }
                        }
                    }
                    render_event_on_overlay_with_seq(&app, &state, event, hash, None, Some(seq))
                }
                "overlay_set_zoom" => {
                    let factor = req.params.get("factor").and_then(|v| v.as_f64()).unwrap_or(1.0).clamp(0.5, 2.5);
                    let win = ensure_overlay_window(&app, "assets/overlay.html")?;
                    overlay_win::set_webview_zoom(&win, factor)?;
                    let _ = win.eval("if (window.cxlFitAllMasteries) { window.cxlFitAllMasteries(); }");
                    Ok(json!({ "factor": factor }))
                }
                "overlay_set_click_through" => {
                    let enabled = req.params.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
                    let win = ensure_overlay_window(&app, "assets/overlay.html")?;
                    *state.click_through.lock().unwrap() = enabled;
                    overlay_win::configure_overlay_window(&win, enabled)?;
                    let _ = win.eval(&format!("window.setOverlayModeLabel && window.setOverlayModeLabel({enabled});"));
                    Ok(json!({ "click_through": enabled }))
                }
                "eval_overlay" => {
                    let code = req.params.get("code").and_then(|v| v.as_str()).unwrap_or("");
                    let win = ensure_overlay_window(&app, "assets/overlay.html")?;
                    win.eval(code).map_err(|e| e.to_string())?;
                    Ok(json!({ "ok": true }))
                }
                "eval_overlay_json" => {
                    let code = req.params.get("code").and_then(|v| v.as_str()).unwrap_or("null");
                    let win = app.get_webview_window("overlay").ok_or("overlay missing")?;
                    overlay_win::eval_js_json(&win, code)
                }
                "overlay_screenshot" => {
                    let path = req.params.get("path").and_then(|v| v.as_str()).ok_or("missing path")?;
                    let snap = req.params.get("snap_opaque").and_then(|v| v.as_bool()).unwrap_or(true);
                    let win = app.get_webview_window("overlay").ok_or("overlay missing")?;
                    if snap {
                        snap_overlay_opaque_before_capture(&win, &state);
                    }
                    let bytes = overlay_win::capture_overlay_png_cdp(&win, &PathBuf::from(path))?;
                    Ok(json!({ "path": path, "bytes": bytes, "snapped_opaque": snap }))
                }
                "overlay_screenshot_auto" => {
                    let win = app.get_webview_window("overlay").ok_or("overlay missing")?;
                    snap_overlay_opaque_before_capture(&win, &state);
                    let dir = state.screenshot_folder.lock().unwrap().clone();
                    std::fs::create_dir_all(&dir).map_err(|e| format!("mkdir screenshots failed: {e}"))?;
                    let ts = std::time::SystemTime::now()
                        .duration_since(std::time::UNIX_EPOCH)
                        .map(|d| d.as_secs())
                        .unwrap_or(0);
                    let file = dir.join(format!("overlay_{ts}.png"));
                    let bytes = overlay_win::capture_overlay_png_cdp(&win, &file)?;
                    Ok(json!({ "path": file.display().to_string(), "bytes": bytes }))
                }
                "overlay_set_opacity" => {
                    let op = req.params.get("opacity").and_then(|v| v.as_f64()).unwrap_or(0.85).clamp(0.3, 1.0);
                    *state.opacity.lock().unwrap() = op;
                    if let Some(win) = app.get_webview_window("overlay") {
                        let _ = win.eval(&format!("window.setOverlayOpacity && window.setOverlayOpacity({op});"));
                    }
                    Ok(json!({ "opacity": op }))
                }
                "overlay_set_scale" => {
                    let auto = req.params.get("auto").and_then(|v| v.as_bool()).unwrap_or(true);
                    let pct = req.params.get("scale").and_then(|v| v.as_u64()).unwrap_or(100).clamp(70, 200) as u32;
                    *state.overlay_scale_auto.lock().unwrap() = auto;
                    *state.overlay_scale.lock().unwrap() = pct;
                    let eff = if auto { 1.0 } else { (pct as f64) / 100.0 };
                    if let Some(win) = app.get_webview_window("overlay") {
                        let _ = win.eval(&format!("window.setOverlayScale && window.setOverlayScale({eff:.4});"));
                    }
                    Ok(json!({ "auto": auto, "scale": pct, "effective": eff }))
                }
                "overlay_set_cdp_metrics" => {
                    let w = req.params.get("width").and_then(|v| v.as_u64()).unwrap_or(0) as u32;
                    let h = req.params.get("height").and_then(|v| v.as_u64()).unwrap_or(0) as u32;
                    let dpr = req.params.get("dpr").and_then(|v| v.as_f64()).unwrap_or(1.0);
                    let win = ensure_overlay_window(&app, "assets/overlay.html")?;
                    overlay_win::set_cdp_device_metrics(&win, w, h, dpr)?;
                    let _ = win.eval("if (window.cxlRescaleCharts) window.cxlRescaleCharts(); if (window.cxlFitAllMasteries) window.cxlFitAllMasteries();");
                    Ok(json!({ "width": w, "height": h, "dpr": dpr }))
                }
                "overlay_hide" => {
                    hide_overlay_clean(&app, &state)?;
                    Ok(json!({ "visible": false }))
                }
                "overlay_status" => {
                    let inspect = app
                        .get_webview_window("overlay")
                        .and_then(|w| overlay_win::inspect_overlay(&w).ok());
                    let (fg_hwnd, fg_title) = overlay_win::current_foreground();
                    Ok(json!({
                        "visible": *state.visible.lock().unwrap(),
                        "hash": state.current_hash.lock().unwrap().clone(),
                        "last_auto_hash": state.last_auto_hash.lock().unwrap().clone(),
                        "click_through": *state.click_through.lock().unwrap(),
                        "opacity": *state.opacity.lock().unwrap(),
                        "duration": *state.duration.lock().unwrap(),
                        "auto_popup_count": state.auto_popup_count.load(Ordering::SeqCst),
                        "foreground_hwnd": fg_hwnd,
                        "foreground_title": fg_title,
                        "inspect": inspect,
                    }))
                }
                "set_qa_auto_mask" => {
                    let enabled = req.params.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
                    state.qa_mask_auto_overlay.store(enabled, Ordering::SeqCst);
                    Ok(json!({ "enabled": enabled }))
                }
                "set_duration" => {
                    let secs = req.params.get("seconds").and_then(|v| v.as_u64()).unwrap_or(60).min(600) as u32;
                    *state.duration.lock().unwrap() = secs;
                    let _ = sidecar_mgr.call("save_settings", json!({ "duration": secs }));
                    Ok(json!({ "duration": secs }))
                }
                "set_watch_dir" => {
                    let path = req.params.get("path").and_then(|v| v.as_str()).unwrap_or("");
                    sidecar_mgr.call("set_watch_dir", json!({ "path": path }))
                }
                "set_start_with_windows" => {
                    let enabled = req.params.get("enabled").and_then(|v| v.as_bool()).unwrap_or(false);
                    let (target, disabled_legacy) = os_dialogs::set_start_with_windows(enabled)?;
                    let saved = sidecar_mgr.call("save_settings", json!({ "start_with_windows": enabled }))?;
                    state.apply_settings_json(&saved);
                    Ok(json!({ "enabled": enabled, "target": target, "disabled_legacy": disabled_legacy }))
                }
                "get_takeover_info" => {
                    let marker_path = sidecar::app_data_dir().join(takeover::TAKEOVER_MARKER_NAME);
                    let marker = std::fs::read_to_string(&marker_path)
                        .ok()
                        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
                        .unwrap_or(Value::Null);
                    Ok(json!({
                        "data_dir": sidecar::app_data_dir().display().to_string(),
                        "marker_exists": marker_path.is_file(),
                        "marker": marker,
                    }))
                }
                "sidecar_call" => {
                    let m = req.params.get("method").and_then(|v| v.as_str()).ok_or("missing method")?;
                    let p = req.params.get("params").cloned().unwrap_or(json!({}));
                    sidecar_mgr.call(m, p)
                }
                "quit" => {
                    let resp = RpcResp {
                        id: req_id,
                        ok: true,
                        result: Some(json!({ "bye": true })),
                        error: None,
                    };
                    let _ = writeln!(stdout, "{}", serde_json::to_string(&resp).unwrap());
                    let _ = stdout.flush();
                    dismiss_upload_prompt(&app, &sidecar_mgr);
                    if sidecar_mgr.shutdown() {
                        app.exit(0);
                    }
                    return Ok(json!({ "bye": true }));
                }
                other => Err(format!("Unknown QA RPC method: {other}")),
            })();

            let resp = match outcome {
                Ok(val) => RpcResp { id: req_id, ok: true, result: Some(val), error: None },
                Err(err) => RpcResp { id: req_id, ok: false, result: None, error: Some(err) },
            };
            let _ = writeln!(stdout, "{}", serde_json::to_string(&resp).unwrap());
            let _ = stdout.flush();
        }
        if sidecar_mgr.shutdown() {
            app.exit(0);
        }
    });
}

pub fn run(webview2: Option<String>) {
    let args: Vec<String> = std::env::args().collect();
    let gate_c_rpc = args.iter().any(|a| a == "--gate-c-rpc");
    let qa_rpc = args.iter().any(|a| a == "--qa-rpc");
    let bench_mode = args.iter().any(|a| a == "--bench") || qa_rpc;
    let direct_exit = args.iter().any(|a| a == "--direct-exit") || bench_mode;

    let isolated_test = std::env::var("CXL_ISOLATED_TEST").ok().as_deref() == Some("1");
    let state = Arc::new(OverlayState::new());
    let sidecar_mgr = Arc::new(sidecar::SidecarManager::new(
        gate_c_rpc || bench_mode || isolated_test, webview2,
    ));

    let state_setup = Arc::clone(&state);
    let sidecar_setup = Arc::clone(&sidecar_mgr);
    let state_win = Arc::clone(&state);
    let sidecar_win = Arc::clone(&sidecar_mgr);

    let mut builder = tauri::Builder::default()
        .manage(Arc::clone(&state))
        .manage(Arc::clone(&sidecar_mgr))
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            app_info,
            list_monitors,
            telemetry,
            sidecar_get_games,
            sidecar_get_statistics,
            sidecar_get_self_comparison,
            sidecar_update_check,
            feedback,
            sidecar_get_weeklies,
            sidecar_get_players,
            sidecar_save_player_note,
            sidecar_dump_replay_data,
            sidecar_full_analysis,
            sidecar_get_game_chat,
            sidecar_get_monitor_status,
            sidecar_get_settings,
            sidecar_save_settings,
            sidecar_reset_settings,
            apply_hotkeys,
            set_hotkey_recording,
            get_hotkey_statuses,
            trigger_hotkey_action,
            reset_overlay_window,
            pick_folder,
            pick_replay_file,
            manual_parse_replay,
            create_desktop_shortcut,
            set_start_with_windows,
            get_diagnostics,
            sidecar_get_overlay_event,
            sidecar_read_replay_factors,
            set_selected_replay,
            overlay_frame_ready,
            switch_overlay_replay,
            show_replay_overlay,
            show_replay_ally_summary,
            show_player_ally_summary,
            open_log_folder,
            send_error_report,
            show_replay_file_overlay,
            overlay_show,
            overlay_hide,
            overlay_set_click_through,
            overlay_set_hit_rects,
            overlay_set_opacity,
            overlay_set_scale,
            overlay_set_zoom,
            overlay_inspect,
            overlay_hit_test,
            overlay_screenshot,
            overlay_screenshot_auto,
            main_screenshot_cdp,
            reveal_in_explorer,
            open_external_url,
            quit_app,
            mark_first_frame,
            overlay_take_pending,
            overlay_take_pending_ally,
            proto_report_click,
        ]);

    if !gate_c_rpc && !bench_mode && !isolated_test {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.show();
                let _ = win.unminimize();
                let _ = win.set_focus();
            }
        }));
    }

    builder
        .on_window_event(move |window, event| {
            if window.label() == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    let to_tray = !direct_exit && *state_win.minimize_to_tray.lock().unwrap();
                    api.prevent_close();
                    let _ = window.hide();
                    if !to_tray {
                        request_app_exit(window.app_handle(), &sidecar_win);
                    } else if sidecar_win.telemetry.prompt_open.load(Ordering::Acquire) {
                        let app = window.app_handle().clone();
                        let sc = Arc::clone(&sidecar_win);
                        tauri::async_runtime::spawn_blocking(move || dismiss_upload_prompt(&app, &sc));
                    }
                }
            }
        })
        .setup(move |app| {
            // Create the main window ourselves so its WebView2 profile lives in our data dir.
            // Without an explicit data_directory, Tauri creates an empty %LOCALAPPDATA%\<identifier> folder.
            if app.get_webview_window("main").is_none() {
                if let Some(mut main_cfg) = app.config().app.windows.iter().find(|w| w.label == "main").cloned() {
                    // Desktop QA must target its own window when a regular instance is open.
                    if isolated_test && qa_rpc {
                        main_cfg.title = format!("CXL Coop Analyzer QA {}", std::process::id());
                    }
                    let initial = startup_ui::load(
                        &sidecar::app_data_dir().join("Settings.json"), sidecar_setup.telemetry.test_mode,
                    );
                    *state_setup.language.lock().unwrap() = initial["language"].as_str().unwrap_or("en").to_string();
                    if initial["dark_theme"] == false {
                        main_cfg.background_color = Some(tauri::window::Color(247, 247, 245, 255));
                    }
                    tauri::WebviewWindowBuilder::from_config(app.handle(), &main_cfg)?
                        .initialization_script(format!("window.__cxlInitial = {initial};"))
                        .data_directory(sidecar::app_data_dir().join("webview2"))
                        .build()?;
                }
            }
            if gate_c_rpc {
                if let Some(main_win) = app.get_webview_window("main") {
                    let _ = main_win.hide();
                }
                let _ = ensure_overlay_window(app.handle(), "overlay_proto.html");
                spawn_gate_c_rpc_loop(app.handle().clone(), Arc::clone(&state_setup));
            } else {
                // Wire real-time sidecar push events (new_replay, player_winrates, game_updated, backfill_progress)
                let app_ev = app.handle().clone();
                let st_ev = Arc::clone(&state_setup);
                let sc_ev = Arc::clone(&sidecar_setup);
                sidecar_setup.set_event_handler(move |ev| {
                    handle_sidecar_event(&app_ev, &st_ev, &sc_ev, ev);
                });

                // Pre-warm sidecar in background while WebView2 renders main chrome
                let sc_warm = Arc::clone(&sidecar_setup);
                let st_warm = Arc::clone(&state_setup);
                let app_warm = app.handle().clone();
                std::thread::spawn(move || {
                    let mut using_defaults = false;
                    let cfg = loop {
                        if sc_warm.is_closing() {
                            return;
                        }
                        let settings = sc_warm.ensure_started()
                            .and_then(|_| sc_warm.call("get_settings", json!({})));
                        if sc_warm.is_closing() {
                            return;
                        }
                        match settings {
                            Ok(cfg) => break cfg,
                            Err(_) => {
                                // Keep the default toggle usable while startup is retried.
                                if !using_defaults {
                                    sidecar::append_startup_log("hotkey.defaults settings unavailable");
                                    register_all_hotkeys(&app_warm, &st_warm, &sc_warm);
                                    using_defaults = true;
                                }
                                std::thread::sleep(sidecar::STARTUP_RETRY);
                            }
                        }
                    };
                    st_warm.apply_settings_json(&cfg);
                    register_all_hotkeys(&app_warm, &st_warm, &sc_warm);
                    if !bench_mode && !gate_c_rpc
                        && cfg.get("start_with_windows").and_then(Value::as_bool) == Some(true)
                    {
                        if let Err(e) = os_dialogs::refresh_startup_path() {
                            sidecar::append_startup_log(&format!("autostart.refresh_failed {e}"));
                        }
                    }
                    if !bench_mode && *st_warm.start_minimized.lock().unwrap() {
                        if let Some(w) = app_warm.get_webview_window("main") {
                            let _ = w.minimize();
                        }
                    }
                    sc_warm.telemetry.startup_complete.store(true, Ordering::Release);
                });
                // Overlay WebView2 is created lazily on first show/hotkey to minimize idle RAM and cold-start time.
                spawn_overlay_switch_worker(app.handle().clone(), Arc::clone(&state_setup), Arc::clone(&sidecar_setup));
                let _ = setup_tray(app.handle(), Arc::clone(&state_setup), Arc::clone(&sidecar_setup));
                if qa_rpc {
                    spawn_qa_rpc_loop(app.handle().clone(), Arc::clone(&state_setup), Arc::clone(&sidecar_setup));
                }
                sidecar::append_startup_log("setup.complete");
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running CXL Coop Analyzer");
}
