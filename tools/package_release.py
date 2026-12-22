"""Assemble portable formal release folder + zip + PE version stamp + privacy scan.

Source code is published on GitHub instead of a bundled source.zip (see export_source_tree /
tools/export_public_source.py). Zero deletions anywhere. Zero hardcoded personal paths.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import zipfile

REPO = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Windows PE RT_VERSION resource stamper (matching v35 packaging/windows_version.py)
# ---------------------------------------------------------------------------
def _wide(text: str) -> bytes:
    return (text + "\0").encode("utf-16le")


def _aligned(data: bytes) -> bytes:
    return data + bytes(-len(data) % 4)


def _block(key: str, value: bytes = b"", children=(), text: bool = False) -> bytes:
    header = _aligned(bytes(6) + _wide(key))
    body = header + value
    for child in children:
        body = _aligned(body) + child
    length = len(value) // 2 if text else len(value)
    return struct.pack("<HHH", len(body), length, int(text)) + body[6:]


def build_version_resource(app_name: str, app_id: str, version: str) -> bytes:
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}(?:\.[1-9][0-9]*)?", version):
        raise ValueError("Version must be YYYY.MM.DD or YYYY.MM.DD.N (N >= 2)")
    parts = tuple(int(item) for item in version.split("."))
    date(*parts[:3])
    if len(parts) == 4 and parts[3] < 2:
        raise ValueError("Subsequent same-day build revision must be >= 2")
    major, minor, patch, revision = parts if len(parts) == 4 else (*parts, 0)
    high, low = (major << 16) | minor, (patch << 16) | revision
    fixed = struct.pack(
        "<13I",
        0xFEEF04BD, 0x10000, high, low, high, low,
        0x3F, 0, 0x40004, 1, 0, 0, 0,
    )
    lang, codepage = 0x0804, 1200
    fields = {
        "ProductName": app_name,
        "FileDescription": app_name,
        "InternalName": app_id,
        "OriginalFilename": app_id + ".exe",
        "FileVersion": version,
        "ProductVersion": version,
        "LegalCopyright": "GPL-3.0 (Forked from Maguro's SCO)",
    }
    strings = [_block(k, _wide(v), text=True) for k, v in fields.items()]
    table = _block(f"{lang:04X}{codepage:04X}", children=strings, text=True)
    translations = _block("Translation", struct.pack("<HH", lang, codepage))
    return _block(
        "VS_VERSION_INFO",
        fixed,
        [
            _block("StringFileInfo", children=[table], text=True),
            _block("VarFileInfo", children=[translations], text=True),
        ],
    )


def stamp_exe_version(exe_path: Path, app_name: str, app_id: str, version: str) -> None:
    if os.name != "nt":
        return
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.BeginUpdateResourceW.argtypes = (wintypes.LPCWSTR, wintypes.BOOL)
    api.BeginUpdateResourceW.restype = wintypes.HANDLE
    api.UpdateResourceW.argtypes = (
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.WORD, ctypes.c_void_p, wintypes.DWORD,
    )
    api.EndUpdateResourceW.argtypes = (wintypes.HANDLE, wintypes.BOOL)
    data = build_version_resource(app_name, app_id, version)
    handle = api.BeginUpdateResourceW(str(exe_path), False)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    # RT_VERSION = 16, ID = 1, lang = 0 (replace default language block cleanly)
    # First clear lang 0x0409 if tauri_build stamped one, then write 0x0804 and 0x0000
    api.UpdateResourceW(handle, 16, 1, 0x0409, None, 0)
    if not api.UpdateResourceW(handle, 16, 1, 0x0804, data, len(data)):
        err = ctypes.get_last_error()
        api.EndUpdateResourceW(handle, True)
        raise ctypes.WinError(err)
    if not api.EndUpdateResourceW(handle, False):
        raise ctypes.WinError(ctypes.get_last_error())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def copy_tree_clean(src: Path, dst: Path) -> int:
    count = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        rel = Path(root).relative_to(src)
        for fname in files:
            if fname.endswith((".pyc", ".pyo")):
                continue
            target = dst / rel / fname
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(root) / fname, target)
            count += 1
    return count


def verify_mutator_icons() -> tuple[int, int]:
    layouts = REPO / "ui" / "assets" / "layouts"
    icons_dir = REPO / "ui" / "assets" / "Mutator Icons"
    actual = {p.name for p in icons_dir.iterdir() if p.is_file()}
    spec = json.loads((layouts / "mutator_icons.json").read_text(encoding="utf-8"))
    fb = spec.get("fallback")
    if fb not in actual:
        raise RuntimeError(f"Fallback mutator icon missing (exact case): {fb}")
    icons = spec.get("icons") or {}
    missing = [f"{k} -> {v}" for k, v in icons.items() if v not in actual]
    if missing:
        raise RuntimeError(f"mutator_icons.json references missing/wrong-case files: {missing}")
    catalog = json.loads((layouts / "catalog.json").read_text(encoding="utf-8"))
    uncovered = [c["id"] for c in catalog if c.get("id") not in icons]
    if uncovered:
        raise RuntimeError(f"catalog.json ids missing from mutator_icons.json: {uncovered}")
    return len(icons), len(actual)


SOURCE_TOP_FILES = [
    "LICENSE", "README.md", "README.zh-CN.md", "THIRD_PARTY_NOTICES.txt", "package.json",
    "src-tauri/Cargo.toml", "src-tauri/Cargo.lock", "src-tauri/tauri.conf.json", "src-tauri/build.rs",
    "tools/package_release.py", "tools/export_public_source.py",
]
SOURCE_DIRS = ["src-tauri/src", "src-tauri/icons", "ui", "sidecar"]
SOURCE_EXCLUDE_DIRS = {"__pycache__", ".git", "target", "node_modules"}
SOURCE_EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".pdb", ".sc2replay")


def iter_source_files():
    """Yield repo-relative POSIX paths of the public source set (same set the old source.zip held)."""
    for rel in SOURCE_TOP_FILES:
        if (REPO / rel).is_file():
            yield rel
    for rel_dir in SOURCE_DIRS:
        base = REPO / rel_dir
        if not base.is_dir():
            continue
        for root, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in SOURCE_EXCLUDE_DIRS)
            for fn in sorted(files):
                if not fn.lower().endswith(SOURCE_EXCLUDE_SUFFIXES):
                    yield (Path(root) / fn).relative_to(REPO).as_posix()


def export_source_tree(dest: Path) -> int:
    """Copy the public source set into dest (used for the GitHub repository)."""
    count = 0
    for rel in iter_source_files():
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, target)
        count += 1
    return count


def build_source_zip(dest_zip: Path) -> int:
    """Create GPL-3.0 corresponding source archive (excludes build outputs, node_modules, .git, personal data)."""
    include_top_files = [
        "LICENSE",
        "README.md",
        "THIRD_PARTY_NOTICES.txt",
        "package.json",
        "src-tauri/Cargo.toml",
        "src-tauri/Cargo.lock",
        "src-tauri/tauri.conf.json",
        "src-tauri/build.rs",
        "tools/package_release.py",
    ]
    include_dirs = [
        "src-tauri/src",
        "src-tauri/icons",
        "ui",
        "sidecar",
    ]
    exclude_dir_names = {"__pycache__", ".git", "target", "node_modules"}
    exclude_suffixes = (".pyc", ".pyo", ".pdb", ".sc2replay")

    count = 0
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel_str in include_top_files:
            p = REPO / rel_str
            if p.is_file():
                zf.write(p, arcname=f"source/{rel_str}")
                count += 1
        for rel_dir in include_dirs:
            base = REPO / rel_dir
            if not base.is_dir():
                continue
            for root, dirs, files in os.walk(base):
                dirs[:] = sorted(d for d in dirs if d not in exclude_dir_names)
                for fn in sorted(files):
                    if fn.lower().endswith(exclude_suffixes):
                        continue
                    fp = Path(root) / fn
                    arc = f"source/{fp.relative_to(REPO).as_posix()}"
                    zf.write(fp, arcname=arc)
                    count += 1
    return count


def build_release_zip(release_dir: Path, zip_path: Path) -> int:
    count = 0
    root_folder = release_dir.name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(release_dir):
            dirs.sort()
            for fn in sorted(files):
                fp = Path(root) / fn
                rel = fp.relative_to(release_dir).as_posix()
                # Store already-compressed source.zip without double-compressing
                comp = zipfile.ZIP_STORED if fn.lower().endswith(".zip") else zipfile.ZIP_DEFLATED
                zf.write(fp, arcname=f"{root_folder}/{rel}", compress_type=comp)
                count += 1
    return count


def scan_privacy(release_dir: Path, forbidden_terms: list[str]) -> dict:
    """Scan every file in release_dir AND every member inside source.zip (UTF-8 + UTF-16LE + ASCII)."""
    patterns: list[tuple[str, bytes, bytes]] = []
    for term in forbidden_terms:
        t = term.strip()
        if not t:
            continue
        patterns.append((t, t.lower().encode("utf-8"), t.lower().encode("utf-16le")))

    # Also check forbidden file types (replays, caches, Settings.json)
    forbidden_filenames = {
        "settings.json",
        "cache_overall_stats",
        "cache_overall_stats_history",
        "cache_replay_factor_evidence.json",
        "replay_files.json",
        "replay_matches.json",
    }

    app_hits = []
    third_party_hits = []
    bad_files = []
    scanned_files = 0

    def check_bytes(label: str, raw: bytes, is_third_party: bool):
        low_u8 = raw.lower()
        # Check UTF-16LE for Windows wide strings too
        for term, b8, b16 in patterns:
            hit = b8 in low_u8 or (b16 in raw) or (term.encode("utf-16le") in raw)
            if hit:
                rec = {"file": label, "term": term}
                if is_third_party:
                    third_party_hits.append(rec)
                else:
                    app_hits.append(rec)

    for fp in sorted(release_dir.rglob("*")):
        if not fp.is_file():
            continue
        rel = fp.relative_to(release_dir).as_posix()
        scanned_files += 1
        if fp.name.lower() in forbidden_filenames or fp.suffix.lower() == ".sc2replay":
            bad_files.append(rel)
        is_tp = rel.startswith("sidecar_runtime/")
        if rel == "source.zip":
            with zipfile.ZipFile(fp, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    scanned_files += 1
                    member_name = info.filename
                    base = Path(member_name).name.lower()
                    if base in forbidden_filenames or base.endswith(".sc2replay"):
                        bad_files.append(f"source.zip::{member_name}")
                    raw = zf.read(info)
                    check_bytes(f"source.zip::{member_name}", raw, is_third_party=False)
        else:
            raw = fp.read_bytes()
            check_bytes(rel, raw, is_third_party=is_tp)

    return {
        "scanned_entries": scanned_files,
        "terms_checked": len(patterns),
        "app_hits": app_hits,
        "third_party_hits": third_party_hits,
        "forbidden_files": bad_files,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True, help="Release folder, e.g. .../release_2026.12.22.3")
    ap.add_argument("--zip-path", type=Path, default=None, help="Release zip path (defaults to <out-dir>.zip)")
    ap.add_argument("--version", default="2026.12.22.3")
    ap.add_argument("--ref-seed", type=Path, default=None, help="Optional reference seed_factors.py to verify SHA-256")
    ap.add_argument("--forbid", action="append", default=[], help="Forbidden privacy substring to scan for")
    ap.add_argument("--forbid-file", type=Path, default=None, help="Optional file with one forbidden substring per line")
    ap.add_argument("--report-json", type=Path, default=None, help="Optional path to save machine-readable build report")
    args = ap.parse_args()

    mapped_cnt, file_cnt = verify_mutator_icons()
    out_dir: Path = args.out_dir
    zip_path: Path = args.zip_path or out_dir.with_name(out_dir.name + ".zip")  # with_suffix would eat ".3"
    out_dir.mkdir(parents=True, exist_ok=True)

    exe_src = args.build_dir / "release" / "CXLCoopAnalyzer.exe"
    if not exe_src.is_file():
        raise SystemExit(f"Release EXE not found: {exe_src}")

    exe_dst = out_dir / "CXLCoopAnalyzer.exe"
    shutil.copy2(exe_src, exe_dst)
    stamp_exe_version(exe_dst, "CXL Coop Analyzer", "CXLCoopAnalyzer", args.version)

    shutil.copy2(REPO / "README.md", out_dir / "README.md")
    shutil.copy2(REPO / "README.zh-CN.md", out_dir / "README.zh-CN.md")
    shutil.copy2(REPO / "LICENSE", out_dir / "LICENSE")
    shutil.copy2(REPO / "THIRD_PARTY_NOTICES.txt", out_dir / "THIRD_PARTY_NOTICES.txt")

    copy_tree_clean(args.build_dir / "sidecar_runtime", out_dir / "sidecar_runtime")
    copy_tree_clean(REPO / "sidecar", out_dir / "sidecar")

    src_count = 0  # source is published on GitHub, no source.zip

    # Verify seed_factors.py SHA-256
    pkg_seed_sha = sha256_file(out_dir / "sidecar" / "sco_brutal_plus" / "seed_factors.py")
    if args.ref_seed and args.ref_seed.is_file():
        ref_seed_sha = sha256_file(args.ref_seed)
        if pkg_seed_sha != ref_seed_sha:
            raise RuntimeError(f"seed_factors.py mismatch: ref={ref_seed_sha} pkg={pkg_seed_sha}")

    # Verify ZERO .pyc files shipped
    pyc_files = [str(p.relative_to(out_dir)) for p in out_dir.rglob("*.pyc") if p.is_file()]
    if pyc_files:
        raise RuntimeError(f"Unexpected .pyc files in release: {pyc_files[:10]}")

    # Build final release zip
    zip_entries = build_release_zip(out_dir, zip_path)

    # Privacy scan
    forbidden = list(args.forbid)
    if args.forbid_file and args.forbid_file.is_file():
        for ln in args.forbid_file.read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.strip().startswith("#"):
                forbidden.append(ln.strip())
    privacy = scan_privacy(out_dir, forbidden)

    total_bytes = sum(f.stat().st_size for f in out_dir.rglob("*") if f.is_file())
    file_count = sum(1 for f in out_dir.rglob("*") if f.is_file())
    summary = {
        "version": args.version,
        "release_dir": str(out_dir),
        "release_zip": str(zip_path),
        "release_zip_bytes": zip_path.stat().st_size,
        "release_zip_sha256": sha256_file(zip_path),
        "release_zip_entries": zip_entries,
        "exe_bytes": exe_dst.stat().st_size,
        "exe_sha256": sha256_file(exe_dst),
        "source_url": f"https://github.com/cxl99999/CXLCoopAnalyzer/tree/v{args.version}",
        "total_files": file_count,
        "total_bytes": total_bytes,
        "pyc_count": len(pyc_files),
        "seed_factors_sha256": pkg_seed_sha,
        "mutator_icons_mapped": mapped_cnt,
        "mutator_icon_files": file_cnt,
        "privacy_scan": privacy,
    }
    if args.report_json:
        args.report_json.parent.mkdir(parents=True, exist_ok=True)
        args.report_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if privacy["app_hits"] or privacy["forbidden_files"]:
        raise SystemExit(f"PRIVACY AUDIT FAILED: app_hits={privacy['app_hits']} bad_files={privacy['forbidden_files']}")


if __name__ == "__main__":
    main()
