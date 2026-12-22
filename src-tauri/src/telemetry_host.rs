//! Local consent prompt state and opt-in device data. Never serialize settings,
//! registry snapshots, display descriptors, raw error text or command lines.
use serde_json::{json, Value};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::OnceLock;
use std::time::Instant;

pub(crate) struct Host {
    pub test_mode: bool,
    pub startup_complete: AtomicBool,
    pub prompt_open: AtomicBool,
    pub first_frame: OnceLock<u64>,
    webview2: Option<String>,
    started: Instant,
    ready_ms: OnceLock<u64>,
    start_errors: AtomicU32,
    rpc_errors: AtomicU32,
}

impl Host {
    pub fn new(test_mode: bool, webview2: Option<String>) -> Self {
        Self {
            test_mode,
            startup_complete: AtomicBool::new(false),
            prompt_open: AtomicBool::new(false),
            first_frame: OnceLock::new(),
            // The existing detection code can return "fixed:<path>".
            webview2: webview2.filter(|s| {
                s.len() <= 32 && s.split('.').count() == 4
                    && s.split('.').all(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
            }),
            started: Instant::now(),
            ready_ms: OnceLock::new(),
            start_errors: AtomicU32::new(0),
            rpc_errors: AtomicU32::new(0),
        }
    }

    pub fn sidecar_ready(&self) {
        let _ = self.ready_ms.set(self.started.elapsed().as_millis() as u64);
    }

    pub fn start_failed(&self) { self.start_errors.fetch_add(1, Ordering::Relaxed); }
    pub fn rpc_failed(&self) { self.rpc_errors.fetch_add(1, Ordering::Relaxed); }

    pub fn prompt_enabled(&self) -> bool {
        !self.test_mode || std::env::var("CXL_TELEMETRY_PROMPT").as_deref() == Ok("1")
    }

    /// The quick start follows the same rule: isolated runs stay free of dialogs unless asked.
    pub fn guide_enabled(&self) -> bool {
        !self.test_mode || std::env::var("CXL_GUIDE_PROMPT").as_deref() == Ok("1")
    }

    pub fn hardware(&self, monitor_index: usize) -> Value {
        let mut data = json!({
            "errors": {
                "sidecar_start_failed": self.start_errors.load(Ordering::Relaxed),
                "sidecar_rpc_failed": self.rpc_errors.load(Ordering::Relaxed),
            }
        });
        if let Some(ms) = self.ready_ms.get() {
            data["perf"]["sidecar_ready_ms"] = json!(ms);
        }
        if let Some(ms) = self.first_frame.get() {
            data["perf"]["first_frame_ms"] = json!(ms);
        }
        if let Some(version) = &self.webview2 {
            data["webview2"] = json!(version);
        }
        #[cfg(windows)]
        {
            data["os"] = win::os();
            let machine = win::machine();
            if machine.as_object().is_some_and(|m| !m.is_empty()) {
                data["machine"] = machine;
            }
            let monitors = crate::overlay_win::enumerate_monitors();
            let target = monitors.get(monitor_index.saturating_sub(1)).or_else(|| monitors.first());
            let displays: Vec<_> = monitors.iter().take(8)
                .filter(|m| m.width > 0 && m.height > 0)
                .map(|m| json!({
                    "width": m.width, "height": m.height, "scale": m.scale_percent,
                    "primary": m.primary, "overlay": target.is_some_and(|t| t.index == m.index),
                }))
                .collect();
            if !displays.is_empty() {
                data["displays"] = json!(displays);
            }
        }
        data
    }
}

#[cfg(windows)]
mod win {
    use super::*;
    use windows::core::{w, PCWSTR};
    use windows::Win32::Globalization::{GetUserDefaultUILanguage, LCIDToLocaleName};
    use windows::Win32::Graphics::Gdi::{
        EnumDisplayDevicesW, DISPLAY_DEVICEW, DISPLAY_DEVICE_MIRRORING_DRIVER, DISPLAY_DEVICE_REMOTE,
    };
    use windows::Win32::System::Registry::{RegGetValueW, HKEY_LOCAL_MACHINE, RRF_RT_REG_SZ};
    use windows::Win32::System::SystemInformation::{
        GetNativeSystemInfo, GetPhysicallyInstalledSystemMemory, OSVERSIONINFOW, SYSTEM_INFO,
        PROCESSOR_ARCHITECTURE_AMD64, PROCESSOR_ARCHITECTURE_ARM, PROCESSOR_ARCHITECTURE_ARM64,
        PROCESSOR_ARCHITECTURE_INTEL,
    };

    #[link(name = "ntdll")]
    extern "system" {
        fn RtlGetVersion(info: *mut OSVERSIONINFOW) -> i32;
    }

    pub(super) fn os() -> Value {
        let mut os = json!({"name": "Windows"});
        let mut v = OSVERSIONINFOW::default();
        v.dwOSVersionInfoSize = std::mem::size_of_val(&v) as u32;
        if unsafe { RtlGetVersion(&mut v) } == 0 {
            os["version"] = json!(format!("{}.{}.{}", v.dwMajorVersion, v.dwMinorVersion, v.dwBuildNumber));
            os["build"] = json!(v.dwBuildNumber);
        }
        let mut info = SYSTEM_INFO::default();
        unsafe { GetNativeSystemInfo(&mut info); }
        let arch = match unsafe { info.Anonymous.Anonymous.wProcessorArchitecture } {
            PROCESSOR_ARCHITECTURE_AMD64 => Some("x64"),
            PROCESSOR_ARCHITECTURE_ARM64 => Some("arm64"),
            PROCESSOR_ARCHITECTURE_INTEL => Some("x86"),
            PROCESSOR_ARCHITECTURE_ARM => Some("arm"),
            _ => None,
        };
        if let Some(arch) = arch { os["arch"] = json!(arch); }
        let mut buf = [0u16; 85];
        let lang = unsafe { GetUserDefaultUILanguage() };
        if lang != 0 {
            let len = unsafe { LCIDToLocaleName(lang.into(), Some(&mut buf), 0) };
            if (2..=17).contains(&len) {
                if let Ok(name) = String::from_utf16(&buf[..len as usize - 1]) {
                    os["locale"] = json!(name);
                }
            }
        }
        os
    }

    fn model(buf: &[u16]) -> Option<String> {
        let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
        let text = String::from_utf16(&buf[..len]).ok()?;
        let text = text.trim();
        if text.chars().count() > 128 || text.contains(['\\', '/', ':']) || text.chars().any(char::is_control) {
            return None;
        }
        let key: String = text.chars().filter(|c| c.is_alphanumeric()).collect();
        match key.to_ascii_lowercase().as_str() {
            "" | "tobefilledbyoem" | "systemproductname" | "systemmanufacturer" | "systemmodel"
            | "defaultstring" | "none" | "oem" | "na" | "unknown" | "notapplicable" | "notspecified"
            | "notavailable" | "invalid" | "manufacturer" | "productname" => None,
            _ => Some(text.to_owned()),
        }
    }

    fn reg_model(key: PCWSTR, value: PCWSTR) -> Option<String> {
        let mut buf = [0u16; 260];
        let mut bytes = std::mem::size_of_val(&buf) as u32;
        unsafe {
            RegGetValueW(HKEY_LOCAL_MACHINE, key, value, RRF_RT_REG_SZ, None,
                Some(buf.as_mut_ptr().cast()), Some(&mut bytes)).ok().ok()?;
        }
        model(&buf)
    }

    fn gpu_name(buf: &[u16]) -> Option<String> {
        // Some remote-desktop drivers do not set the remote or mirroring flags.
        let name = model(buf)?;
        let lower = name.to_ascii_lowercase();
        let excluded = ["virtual", "remote", "mirror", "basic render", "basic display",
                        "iddcx", "indirect display"];
        (!excluded.iter().any(|s| lower.contains(s))).then_some(name)
    }

    pub(super) fn machine() -> Value {
        let mut m = json!({});
        let bios = w!(r"HARDWARE\DESCRIPTION\System\BIOS");
        for (field, key, name) in [
            ("manufacturer", bios, w!("SystemManufacturer")),
            ("model", bios, w!("SystemProductName")),
            ("cpu", w!(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"), w!("ProcessorNameString")),
        ] {
            if let Some(value) = reg_model(key, name) { m[field] = json!(value); }
        }
        let mut gpu = Vec::new();
        for idx in 0..64 {
            let mut adapter = DISPLAY_DEVICEW::default();
            adapter.cb = std::mem::size_of_val(&adapter) as u32;
            if !unsafe { EnumDisplayDevicesW(PCWSTR::null(), idx, &mut adapter, 0) }.as_bool() {
                break;
            }
            if adapter.StateFlags.0 & (DISPLAY_DEVICE_MIRRORING_DRIVER.0 | DISPLAY_DEVICE_REMOTE.0) != 0 {
                continue;
            }
            if let Some(name) = gpu_name(&adapter.DeviceString) {
                if !gpu.contains(&name) { gpu.push(name); }
            }
            if gpu.len() == 4 { break; }
        }
        if !gpu.is_empty() { m["gpu"] = json!(gpu); }
        let mut kb = 0u64;
        if unsafe { GetPhysicallyInstalledSystemMemory(&mut kb) }.is_ok() {
            let gb = kb.saturating_add(1 << 19) >> 20;
            if gb > 0 { m["ram_gb"] = json!(gb); }
        }
        m
    }

    #[test]
    fn skip_virtual_adapters_before_limiting_gpu_count() {
        let adapters = [
            "Test Virtual Adapter", "REMOTE Desktop", "X-MiRroR Driver",
            "Microsoft Basic Render Driver", "Microsoft Basic Display Adapter",
            "USB IddCx", "Test indirect DISPLAY", "NVIDIA GeForce RTX 4070",
            "Intel(R) Arc(TM) Graphics", "AMD Radeon RX 7800 XT",
        ];
        let kept: Vec<_> = adapters.iter()
            .filter_map(|s| gpu_name(&s.encode_utf16().collect::<Vec<_>>()))
            .take(4).collect();
        assert_eq!(kept, &adapters[7..]);
    }

    #[test]
    fn omit_placeholders_paths_and_runtime_locations() {
        for text in ["To Be Filled By O.E.M.", " System Product Name ", "DEFAULT string", "N/A", r"D:\test"] {
            assert!(model(&text.encode_utf16().collect::<Vec<_>>()).is_none());
        }
        assert_eq!(model(&[65, 66, 0]).as_deref(), Some("AB"));
        assert!(Host::new(true, Some(r"fixed:D:\test".into())).webview2.is_none());
        assert!(Host::new(true, Some("159.0.4402.55".into())).webview2.is_some());
    }
}
