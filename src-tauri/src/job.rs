//! Windows Job Object (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) for process tree lifetime.
//! Guarantees every WebView2 and Python sidecar child exits if the main process exits, crashes, or is force-killed.

#[cfg(windows)]
use std::sync::OnceLock;
#[cfg(windows)]
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
#[cfg(windows)]
use windows::Win32::System::Threading::GetCurrentProcess;

#[cfg(windows)]
#[allow(dead_code)]
struct JobGuard(usize);

#[cfg(windows)]
static JOB_HANDLE: OnceLock<JobGuard> = OnceLock::new();

#[cfg(windows)]
pub fn install_kill_on_close_job() -> Result<(), String> {
    if JOB_HANDLE.get().is_some() {
        return Ok(());
    }
    unsafe {
        // Unnamed job with default (non-inheritable) security attributes:
        // only this main process holds the handle; OS closes it on any termination.
        let job = CreateJobObjectW(None, None).map_err(|e| format!("CreateJobObjectW failed: {e}"))?;
        let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const std::ffi::c_void,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        )
        .map_err(|e| format!("SetInformationJobObject failed: {e}"))?;

        AssignProcessToJobObject(job, GetCurrentProcess())
            .map_err(|e| format!("AssignProcessToJobObject failed: {e}"))?;

        let _ = JOB_HANDLE.set(JobGuard(job.0 as usize));
    }
    Ok(())
}

#[cfg(not(windows))]
pub fn install_kill_on_close_job() -> Result<(), String> {
    Ok(())
}
