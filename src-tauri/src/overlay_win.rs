//! Win32 + WebView2 transparent, click-through, topmost, non-activating overlay management
//! and CDP transparent PNG screenshot capture.

use base64::Engine;
use serde::Serialize;
use std::path::Path;
use std::sync::mpsc;
use std::time::Duration;
use tauri::WebviewWindow;

#[cfg(windows)]
use {
    webview2_com::Microsoft::Web::WebView2::Win32::{
        ICoreWebView2Controller2, COREWEBVIEW2_COLOR,
    },
    webview2_com::CallDevToolsProtocolMethodCompletedHandler,
    windows::core::{Interface, BOOL, HSTRING, PCWSTR},
    windows::Win32::Foundation::{COLORREF, HWND, LPARAM, POINT, RECT},
    windows::Win32::Graphics::Dwm::{
        DwmSetWindowAttribute, DWMWA_BORDER_COLOR, DWMWA_WINDOW_CORNER_PREFERENCE,
        DWMWCP_DONOTROUND,
    },
    windows::Win32::Graphics::Gdi::{
        CombineRgn, CreateRectRgn, DeleteObject, EnumDisplayMonitors, GetMonitorInfoW,
        SetWindowRgn, HDC, HMONITOR, MONITORINFOEXW, RGN_OR,
    },
    windows::Win32::UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI},
    windows::Win32::UI::WindowsAndMessaging::{
        GetForegroundWindow, GetWindowLongPtrW, GetWindowRect, GetWindowTextW,
        IsWindowVisible, SetLayeredWindowAttributes, SetWindowLongPtrW, SetWindowPos,
        ShowWindow, WindowFromPoint, GWL_EXSTYLE, GWL_STYLE, HWND_TOPMOST, LWA_ALPHA,
        SWP_FRAMECHANGED, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW, SW_HIDE,
        WS_EX_APPWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
        WS_EX_TRANSPARENT,
    },
};

#[derive(Debug, Clone, Serialize)]
pub struct MonitorDesc {
    pub index: usize,
    pub name: String,
    pub primary: bool,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub work_x: i32,
    pub work_y: i32,
    pub work_width: i32,
    pub work_height: i32,
    pub dpi_x: u32,
    pub dpi_y: u32,
    pub scale_percent: u32,
}

#[derive(Debug, Clone, Serialize)]
pub struct OverlayInspect {
    pub hwnd: isize,
    pub visible: bool,
    pub style: u32,
    pub ex_style: u32,
    pub has_topmost: bool,
    pub has_toolwindow: bool,
    pub has_appwindow: bool,
    pub has_noactivate: bool,
    pub has_layered: bool,
    pub has_transparent: bool,
    pub rect: [i32; 4],
    pub foreground_hwnd: isize,
    pub foreground_title: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct HitTestSample {
    pub x: i32,
    pub y: i32,
    pub hit_hwnd: isize,
    pub hit_title: String,
    pub is_overlay_or_child: bool,
}

#[cfg(windows)]
fn hwnd_of(win: &WebviewWindow) -> Result<HWND, String> {
    let raw = win.hwnd().map_err(|e| format!("window.hwnd() failed: {e}"))?;
    Ok(HWND(raw.0 as *mut std::ffi::c_void))
}

#[cfg(windows)]
pub fn window_title_of(hwnd: HWND) -> String {
    unsafe {
        let mut buf = [0u16; 256];
        let len = GetWindowTextW(hwnd, &mut buf);
        if len > 0 {
            String::from_utf16_lossy(&buf[..len as usize])
        } else {
            String::new()
        }
    }
}

#[cfg(windows)]
pub fn current_foreground() -> (isize, String) {
    unsafe {
        let fg = GetForegroundWindow();
        (fg.0 as isize, window_title_of(fg))
    }
}

#[cfg(windows)]
pub fn enumerate_monitors() -> Vec<MonitorDesc> {
    unsafe extern "system" fn cb(
        hmon: HMONITOR,
        _hdc: HDC,
        _rc: *mut RECT,
        data: LPARAM,
    ) -> BOOL {
        let list = &mut *(data.0 as *mut Vec<MonitorDesc>);
        let mut mi = MONITORINFOEXW::default();
        mi.monitorInfo.cbSize = std::mem::size_of::<MONITORINFOEXW>() as u32;
        if GetMonitorInfoW(hmon, &mut mi.monitorInfo as *mut _).as_bool() {
            let mut dpi_x = 96u32;
            let mut dpi_y = 96u32;
            let _ = GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, &mut dpi_x, &mut dpi_y);
            let nul = mi.szDevice.iter().position(|&c| c == 0).unwrap_or(mi.szDevice.len());
            let name = String::from_utf16_lossy(&mi.szDevice[..nul]);
            let rc = mi.monitorInfo.rcMonitor;
            let wk = mi.monitorInfo.rcWork;
            list.push(MonitorDesc {
                index: list.len() + 1,
                name,
                primary: (mi.monitorInfo.dwFlags & 1) != 0,
                x: rc.left,
                y: rc.top,
                width: rc.right - rc.left,
                height: rc.bottom - rc.top,
                work_x: wk.left,
                work_y: wk.top,
                work_width: wk.right - wk.left,
                work_height: wk.bottom - wk.top,
                dpi_x,
                dpi_y,
                scale_percent: ((dpi_x * 100) + 48) / 96,
            });
        }
        BOOL(1)
    }

    let mut monitors: Vec<MonitorDesc> = Vec::new();
    unsafe {
        let _ = EnumDisplayMonitors(
            None,
            None,
            Some(cb),
            LPARAM(&mut monitors as *mut _ as isize),
        );
    }
    // Primary monitor first, then left-to-right
    monitors.sort_by_key(|m| (!m.primary, m.x, m.y));
    for (i, m) in monitors.iter_mut().enumerate() {
        m.index = i + 1;
    }
    monitors
}

/// Compute physical overlay geometry matching SCO's placement model:
/// anchored to monitor right/top with width ratio, height = monitor.height - 1
/// (prevents Windows DWM fullscreen exclusive classification over borderless games).
pub fn compute_overlay_rect(
    mon: &MonitorDesc,
    width_ratio: f64,
    height_ratio: f64,
    right_offset: i32,
    top_offset: i32,
) -> (i32, i32, i32, i32) {
    let wr = width_ratio.clamp(0.35, 1.0);
    let hr = height_ratio.clamp(0.35, 1.0);
    let w = ((mon.width as f64) * wr).round() as i32;
    let mut h = ((mon.height as f64) * hr).round() as i32;
    if h >= mon.height {
        h = (mon.height - 1).max(200);
    }
    let x = mon.x + mon.width - w - right_offset;
    let y = mon.y + top_offset;
    (x, y, w, h)
}

#[cfg(windows)]
pub fn configure_overlay_window(win: &WebviewWindow, click_through: bool) -> Result<(), String> {
    let hwnd = hwnd_of(win)?;

    unsafe {
        // Disable Win11 rounded corners & 1px border frame
        let corner_pref = DWMWCP_DONOTROUND;
        let _ = DwmSetWindowAttribute(
            hwnd,
            DWMWA_WINDOW_CORNER_PREFERENCE,
            &corner_pref as *const _ as *const std::ffi::c_void,
            std::mem::size_of_val(&corner_pref) as u32,
        );
        let border_none: u32 = 0xFFFFFFFE; // DWMWA_COLOR_NONE
        let _ = DwmSetWindowAttribute(
            hwnd,
            DWMWA_BORDER_COLOR,
            &border_none as *const _ as *const std::ffi::c_void,
            std::mem::size_of_val(&border_none) as u32,
        );

        // Manage GWL_EXSTYLE directly so tao's WindowFlags diffing never clears WS_VISIBLE.
        // tao's transparent(true) already configured DwmEnableBlurBehindWindow with an empty region
        // for per-pixel alpha compositing with DirectComposition WebView2.
        let mut ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32;
        ex |= WS_EX_TOOLWINDOW.0 | WS_EX_TOPMOST.0;
        ex &= !WS_EX_APPWINDOW.0;
        if click_through {
            ex |= WS_EX_LAYERED.0 | WS_EX_TRANSPARENT.0 | WS_EX_NOACTIVATE.0;
            // The whole window lets the mouse through again, so the interactive outline is not needed.
            let _ = SetWindowRgn(hwnd, None, true);
        } else {
            ex &= !(WS_EX_LAYERED.0 | WS_EX_TRANSPARENT.0 | WS_EX_NOACTIVATE.0);
        }
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex as isize);
        if click_through && std::env::var("CXL_USE_LWA_ALPHA").as_deref() == Ok("1") {
            let _ = SetLayeredWindowAttributes(hwnd, COLORREF(0), 255, LWA_ALPHA);
        }
        let _ = SetWindowPos(
            hwnd,
            Some(HWND_TOPMOST),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        );
    }

    // Explicitly force WebView2 controller default background to RGBA(0,0,0,0)
    win.with_webview(|wv| unsafe {
        let controller = wv.controller();
        if let Ok(c2) = controller.cast::<ICoreWebView2Controller2>() {
            let _ = c2.SetDefaultBackgroundColor(COREWEBVIEW2_COLOR {
                R: 0,
                G: 0,
                B: 0,
                A: 0,
            });
        }
    })
    .map_err(|e| format!("with_webview SetDefaultBackgroundColor failed: {e}"))?;

    Ok(())
}

/// Interactive mode: keep only these client rectangles (physical pixels) as the window's area.
/// Everything outside them is neither drawn nor hit, so clicks reach the windows underneath.
/// An empty list restores the full window.
#[cfg(windows)]
pub fn set_overlay_region(win: &WebviewWindow, rects: &[[i32; 4]]) -> Result<(), String> {
    let hwnd = hwnd_of(win)?;
    unsafe {
        if rects.is_empty() {
            let _ = SetWindowRgn(hwnd, None, true);
            return Ok(());
        }
        let region = CreateRectRgn(0, 0, 0, 0);
        if region.is_invalid() {
            return Err("CreateRectRgn failed".into());
        }
        for r in rects {
            let part = CreateRectRgn(r[0], r[1], r[2], r[3]);
            if !part.is_invalid() {
                let _ = CombineRgn(Some(region), Some(region), Some(part), RGN_OR);
                let _ = DeleteObject(part.into());
            }
        }
        // On success the system owns the region.
        if SetWindowRgn(hwnd, Some(region), true) == 0 {
            let _ = DeleteObject(region.into());
            return Err("SetWindowRgn failed".into());
        }
    }
    Ok(())
}

#[cfg(windows)]
pub fn show_overlay_no_activate(
    win: &WebviewWindow,
    rect: (i32, i32, i32, i32),
    click_through: bool,
) -> Result<(), String> {
    configure_overlay_window(win, click_through)?;
    let hwnd = hwnd_of(win)?;
    let (x, y, w, h) = rect;
    unsafe {
        // Moving between monitors can trigger a synchronous DPI resize. Correct it once.
        let place = || SetWindowPos(
            hwnd, Some(HWND_TOPMOST), x, y, w, h,
            SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED,
        );
        let _ = place();
        let mut actual = RECT::default();
        if GetWindowRect(hwnd, &mut actual).is_ok()
            && (actual.right - actual.left, actual.bottom - actual.top) != (w, h)
        {
            let _ = place();
        }
    }
    // Re-assert WebView2 bounds & transparent background after resize
    let _ = win.with_webview(move |wv| unsafe {
        let controller = wv.controller();
        let bounds = RECT {
            left: 0,
            top: 0,
            right: w,
            bottom: h,
        };
        let _ = controller.SetBounds(bounds);
        if let Ok(c2) = controller.cast::<ICoreWebView2Controller2>() {
            let _ = c2.SetDefaultBackgroundColor(COREWEBVIEW2_COLOR {
                R: 0,
                G: 0,
                B: 0,
                A: 0,
            });
        }
    });
    Ok(())
}

#[cfg(windows)]
pub fn hide_overlay(win: &WebviewWindow) -> Result<(), String> {
    let hwnd = hwnd_of(win)?;
    unsafe {
        let _ = ShowWindow(hwnd, SW_HIDE);
    }
    Ok(())
}

#[cfg(windows)]
pub fn set_webview_zoom(win: &WebviewWindow, factor: f64) -> Result<(), String> {
    let clamped = factor.clamp(0.5, 2.5);
    win.with_webview(move |wv| unsafe {
        let _ = wv.controller().SetZoomFactor(clamped);
    })
    .map_err(|e| format!("SetZoomFactor failed: {e}"))
}

#[cfg(windows)]
pub fn inspect_overlay(win: &WebviewWindow) -> Result<OverlayInspect, String> {
    let hwnd = hwnd_of(win)?;
    unsafe {
        let style = GetWindowLongPtrW(hwnd, GWL_STYLE) as u32;
        let ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32;
        let mut rc = RECT::default();
        let _ = GetWindowRect(hwnd, &mut rc);
        let visible = IsWindowVisible(hwnd).as_bool();
        let (fg_hwnd, fg_title) = current_foreground();
        Ok(OverlayInspect {
            hwnd: hwnd.0 as isize,
            visible,
            style,
            ex_style: ex,
            has_topmost: (ex & WS_EX_TOPMOST.0) != 0,
            has_toolwindow: (ex & WS_EX_TOOLWINDOW.0) != 0,
            has_appwindow: (ex & WS_EX_APPWINDOW.0) != 0,
            has_noactivate: (ex & WS_EX_NOACTIVATE.0) != 0,
            has_layered: (ex & WS_EX_LAYERED.0) != 0,
            has_transparent: (ex & WS_EX_TRANSPARENT.0) != 0,
            rect: [rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top],
            foreground_hwnd: fg_hwnd,
            foreground_title: fg_title,
        })
    }
}

#[cfg(windows)]
pub fn hit_test_point(win: &WebviewWindow, x: i32, y: i32) -> Result<HitTestSample, String> {
    use windows::Win32::UI::WindowsAndMessaging::{GetAncestor, GA_ROOT};
    let overlay_hwnd = hwnd_of(win)?;
    unsafe {
        let hit = WindowFromPoint(POINT { x, y });
        let root = if hit.0.is_null() {
            hit
        } else {
            GetAncestor(hit, GA_ROOT)
        };
        let is_overlay = hit == overlay_hwnd || root == overlay_hwnd;
        let title = if root.0.is_null() {
            window_title_of(hit)
        } else {
            let t = window_title_of(root);
            if t.is_empty() { window_title_of(hit) } else { t }
        };
        Ok(HitTestSample {
            x,
            y,
            hit_hwnd: hit.0 as isize,
            hit_title: title,
            is_overlay_or_child: is_overlay,
        })
    }
}

/// Capture the overlay's live WebView2 surface as a 32-bit transparent RGBA PNG via CDP:
/// 1) Emulation.setDefaultBackgroundColorOverride -> RGBA(0,0,0,0)
/// 2) Page.captureScreenshot -> format=png, fromSurface=true
/// Never produces blank GDI/BitBlt images and preserves true per-pixel alpha transparency.
#[cfg(windows)]
pub fn capture_overlay_png_cdp(win: &WebviewWindow, dest_path: &Path) -> Result<usize, String> {
    if let Some(parent) = dest_path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("mkdir failed: {e}"))?;
    }

    // Step 1: set CDP transparent background override
    let (tx1, rx1) = mpsc::channel::<Result<(), String>>();
    win.with_webview(move |wv| unsafe {
        let core = match wv.controller().CoreWebView2() {
            Ok(c) => c,
            Err(e) => {
                let _ = tx1.send(Err(format!("CoreWebView2 failed: {e}")));
                return;
            }
        };
        let method = HSTRING::from("Emulation.setDefaultBackgroundColorOverride");
        let params = HSTRING::from(r#"{"color":{"r":0,"g":0,"b":0,"a":0}}"#);
        let tx1_cb = tx1.clone();
        let handler = CallDevToolsProtocolMethodCompletedHandler::create(Box::new(move |hr, _res| {
            let _ = tx1_cb.send(hr.map(|_| ()).map_err(|e| format!("Emulation override error: {e}")));
            Ok(())
        }));
        if let Err(e) = core.CallDevToolsProtocolMethod(
            PCWSTR(method.as_ptr()),
            PCWSTR(params.as_ptr()),
            &handler,
        ) {
            let _ = tx1.send(Err(format!("CallDevToolsProtocolMethod(Emulation) failed: {e}")));
        }
    })
    .map_err(|e| format!("with_webview step 1 failed: {e}"))?;

    rx1.recv_timeout(Duration::from_secs(10))
        .map_err(|_| "Timeout waiting for CDP Emulation.setDefaultBackgroundColorOverride".to_string())??;

    // Step 2: capture PNG screenshot from live compositor surface
    let (tx2, rx2) = mpsc::channel::<Result<String, String>>();
    win.with_webview(move |wv| unsafe {
        let core = match wv.controller().CoreWebView2() {
            Ok(c) => c,
            Err(e) => {
                let _ = tx2.send(Err(format!("CoreWebView2 failed: {e}")));
                return;
            }
        };
        let method = HSTRING::from("Page.captureScreenshot");
        let params = HSTRING::from(r#"{"format":"png","fromSurface":true}"#);
        let tx2_cb = tx2.clone();
        let handler = CallDevToolsProtocolMethodCompletedHandler::create(Box::new(move |hr, res| {
            match hr {
                Ok(()) => {
                    let _ = tx2_cb.send(Ok(res));
                }
                Err(e) => {
                    let _ = tx2_cb.send(Err(format!("Page.captureScreenshot error: {e}")));
                }
            }
            Ok(())
        }));
        if let Err(e) = core.CallDevToolsProtocolMethod(
            PCWSTR(method.as_ptr()),
            PCWSTR(params.as_ptr()),
            &handler,
        ) {
            let _ = tx2.send(Err(format!("CallDevToolsProtocolMethod(Page.captureScreenshot) failed: {e}")));
        }
    })
    .map_err(|e| format!("with_webview step 2 failed: {e}"))?;

    let json_str = rx2
        .recv_timeout(Duration::from_secs(15))
        .map_err(|_| "Timeout waiting for CDP Page.captureScreenshot".to_string())??;

    let parsed: serde_json::Value =
        serde_json::from_str(&json_str).map_err(|e| format!("Invalid CDP JSON: {e}"))?;
    let b64 = parsed
        .get("data")
        .and_then(|v| v.as_str())
        .ok_or_else(|| format!("CDP response missing data field: {json_str}"))?;
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(b64)
        .map_err(|e| format!("Base64 decode failed: {e}"))?;

    std::fs::write(dest_path, &bytes).map_err(|e| format!("Write PNG failed: {e}"))?;
    Ok(bytes.len())
}

/// QA-only CDP viewport & DPR emulation for verifying 1440p / 4K / multi-DPI scaling on a 1080p host.
/// Passing width == 0 or height == 0 clears the override cleanly.
#[cfg(windows)]
pub fn set_cdp_device_metrics(
    win: &WebviewWindow,
    width: u32,
    height: u32,
    dpr: f64,
) -> Result<(), String> {
    let (tx, rx) = mpsc::channel::<Result<(), String>>();
    let clear = width == 0 || height == 0;
    let params_json = if clear {
        "{}".to_string()
    } else {
        format!(
            r#"{{"width":{width},"height":{height},"deviceScaleFactor":{dpr:.4},"mobile":false}}"#
        )
    };
    let method_name = if clear {
        "Emulation.clearDeviceMetricsOverride"
    } else {
        "Emulation.setDeviceMetricsOverride"
    };
    win.with_webview(move |wv| unsafe {
        let core = match wv.controller().CoreWebView2() {
            Ok(c) => c,
            Err(e) => {
                let _ = tx.send(Err(format!("CoreWebView2 failed: {e}")));
                return;
            }
        };
        let method = HSTRING::from(method_name);
        let params = HSTRING::from(params_json);
        let tx_cb = tx.clone();
        let handler = CallDevToolsProtocolMethodCompletedHandler::create(Box::new(move |hr, _res| {
            let _ = tx_cb.send(hr.map(|_| ()).map_err(|e| format!("CDP metrics error: {e}")));
            Ok(())
        }));
        if let Err(e) = core.CallDevToolsProtocolMethod(
            PCWSTR(method.as_ptr()),
            PCWSTR(params.as_ptr()),
            &handler,
        ) {
            let _ = tx.send(Err(format!("CallDevToolsProtocolMethod({method_name}) failed: {e}")));
        }
    })
    .map_err(|e| format!("with_webview cdp metrics failed: {e}"))?;

    rx.recv_timeout(Duration::from_secs(10))
        .map_err(|_| "Timeout waiting for CDP device metrics override".to_string())?
}

/// Evaluate a JS expression in a WebView2 window via CDP `Runtime.evaluate` and return its JSON value.
#[cfg(windows)]
pub fn eval_js_json(win: &WebviewWindow, expr: &str) -> Result<serde_json::Value, String> {
    let (tx, rx) = mpsc::channel::<Result<String, String>>();
    let params_json = serde_json::json!({
        "expression": expr,
        "returnByValue": true,
        "awaitPromise": true
    })
    .to_string();
    win.with_webview(move |wv| unsafe {
        let core = match wv.controller().CoreWebView2() {
            Ok(c) => c,
            Err(e) => {
                let _ = tx.send(Err(format!("CoreWebView2 failed: {e}")));
                return;
            }
        };
        let method = HSTRING::from("Runtime.evaluate");
        let params = HSTRING::from(params_json);
        let tx_cb = tx.clone();
        let handler = CallDevToolsProtocolMethodCompletedHandler::create(Box::new(move |hr, res| {
            match hr {
                Ok(()) => {
                    let _ = tx_cb.send(Ok(res));
                }
                Err(e) => {
                    let _ = tx_cb.send(Err(format!("Runtime.evaluate error: {e}")));
                }
            }
            Ok(())
        }));
        if let Err(e) = core.CallDevToolsProtocolMethod(
            PCWSTR(method.as_ptr()),
            PCWSTR(params.as_ptr()),
            &handler,
        ) {
            let _ = tx.send(Err(format!("CallDevToolsProtocolMethod(Runtime.evaluate) failed: {e}")));
        }
    })
    .map_err(|e| format!("with_webview Runtime.evaluate failed: {e}"))?;

    let raw = rx
        .recv_timeout(Duration::from_secs(10))
        .map_err(|_| "Timeout waiting for CDP Runtime.evaluate".to_string())??;
    let parsed: serde_json::Value =
        serde_json::from_str(&raw).map_err(|e| format!("Invalid CDP JSON: {e}"))?;
    if let Some(exc) = parsed.get("exceptionDetails") {
        return Err(format!("JS exception: {exc}"));
    }
    Ok(parsed
        .get("result")
        .and_then(|r| r.get("value"))
        .cloned()
        .unwrap_or(serde_json::Value::Null))
}
