use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

fn parse_string_map(json: &str, section_key: &str) -> HashMap<String, String> {
    let mut map = HashMap::new();
    let needle = format!("\"{section_key}\"");
    let Some(pos) = json.find(&needle) else {
        return map;
    };
    let rest = &json[pos + needle.len()..];
    let Some(open) = rest.find('{') else {
        return map;
    };
    let bytes = rest.as_bytes();
    let mut i = open + 1;
    let mut depth = 1usize;
    let mut strings: Vec<String> = Vec::new();
    while i < bytes.len() && depth > 0 {
        match bytes[i] {
            b'{' => {
                depth += 1;
                i += 1;
            }
            b'}' => {
                depth -= 1;
                i += 1;
            }
            b'"' => {
                i += 1;
                let mut s = String::new();
                while i < bytes.len() {
                    if bytes[i] == b'\\' && i + 1 < bytes.len() {
                        i += 1;
                        match bytes[i] {
                            b'"' => s.push('"'),
                            b'\\' => s.push('\\'),
                            b'/' => s.push('/'),
                            b'n' => s.push('\n'),
                            b'r' => s.push('\r'),
                            b't' => s.push('\t'),
                            other => s.push(other as char),
                        }
                        i += 1;
                    } else if bytes[i] == b'"' {
                        i += 1;
                        break;
                    } else {
                        let ch = rest[i..].chars().next().unwrap();
                        s.push(ch);
                        i += ch.len_utf8();
                    }
                }
                if depth == 1 {
                    strings.push(s);
                }
            }
            _ => i += 1,
        }
    }
    for pair in strings.chunks_exact(2) {
        map.insert(pair[0].clone(), pair[1].clone());
    }
    map
}

fn parse_top_string(json: &str, key: &str) -> Option<String> {
    let needle = format!("\"{key}\"");
    let pos = json.find(&needle)?;
    let rest = &json[pos + needle.len()..];
    let colon = rest.find(':')?;
    let after = rest[colon + 1..].trim_start();
    if !after.starts_with('"') {
        return None;
    }
    let inner = &after[1..];
    let end = inner.find('"')?;
    Some(inner[..end].to_string())
}

fn parse_catalog_ids(json: &str) -> Vec<String> {
    let mut ids = Vec::new();
    let mut rest = json;
    while let Some(pos) = rest.find("\"id\"") {
        rest = &rest[pos + 4..];
        let Some(colon) = rest.find(':') else { break };
        let after = rest[colon + 1..].trim_start();
        if let Some(stripped) = after.strip_prefix('"') {
            if let Some(end) = stripped.find('"') {
                ids.push(stripped[..end].to_string());
                rest = &stripped[end + 1..];
                continue;
            }
        }
    }
    ids
}

fn validate_mutator_icons() {
    let ui_assets = Path::new("../ui/assets");
    let icons_dir = ui_assets.join("Mutator Icons");
    let map_path = ui_assets.join("layouts/mutator_icons.json");
    let catalog_path = ui_assets.join("layouts/catalog.json");
    let game_names_path = ui_assets.join("layouts/game_names.json");

    println!("cargo:rerun-if-changed={}", map_path.display());
    println!("cargo:rerun-if-changed={}", catalog_path.display());
    println!("cargo:rerun-if-changed={}", game_names_path.display());
    println!("cargo:rerun-if-changed={}", icons_dir.display());

    // Exact case-sensitive file set on disk (Windows Path::exists is case-insensitive!).
    let mut actual_files: HashSet<String> = HashSet::new();
    let entries = fs::read_dir(&icons_dir)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", icons_dir.display()));
    for entry in entries {
        let entry = entry.expect("dir entry");
        if entry.file_type().map(|t| t.is_file()).unwrap_or(false) {
            if let Some(name) = entry.file_name().to_str() {
                actual_files.insert(name.to_string());
            }
        }
    }

    let map_text = fs::read_to_string(&map_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", map_path.display()));
    let fallback = parse_top_string(&map_text, "fallback")
        .expect("mutator_icons.json missing top-level \"fallback\" string");
    assert!(
        actual_files.contains(&fallback),
        "Fallback mutator icon \"{fallback}\" missing (exact case) in {}",
        icons_dir.display()
    );

    let icons = parse_string_map(&map_text, "icons");
    assert!(
        !icons.is_empty(),
        "mutator_icons.json \"icons\" map must not be empty"
    );

    let mut errors: Vec<String> = Vec::new();
    for (id, filename) in &icons {
        if !actual_files.contains(filename) {
            errors.push(format!(
                "mutator_icons.json maps {id:?} -> {filename:?}, which does not exist (exact case) in Mutator Icons/"
            ));
        }
    }

    // Verify every catalog.json id is covered
    let catalog_text = fs::read_to_string(&catalog_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", catalog_path.display()));
    for id in parse_catalog_ids(&catalog_text) {
        if !icons.contains_key(&id) {
            errors.push(format!("catalog.json mutator id {id:?} missing from mutator_icons.json"));
        }
    }

    // Verify every game_names.json mutators & aliases entry is covered
    let gn_text = fs::read_to_string(&game_names_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", game_names_path.display()));
    for id in parse_string_map(&gn_text, "mutators").keys() {
        if !icons.contains_key(id) {
            errors.push(format!("game_names.json mutator {id:?} missing from mutator_icons.json"));
        }
    }
    for (k, v) in parse_string_map(&gn_text, "aliases") {
        if !icons.contains_key(&k) {
            errors.push(format!("game_names.json alias key {k:?} missing from mutator_icons.json"));
        }
        if !icons.contains_key(&v) {
            errors.push(format!("game_names.json alias value {v:?} missing from mutator_icons.json"));
        }
    }

    if !errors.is_empty() {
        panic!(
            "Mutator icon build-time validation FAILED ({} errors):\n{}",
            errors.len(),
            errors.join("\n")
        );
    }
}

fn main() {
    validate_mutator_icons();
    tauri_build::build()
}
