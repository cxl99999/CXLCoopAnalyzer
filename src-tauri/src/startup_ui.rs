//! Whitelist only the fields needed before the main WebView paints.
use serde_json::{json, Value};
use std::path::Path;

pub fn load(path: &Path) -> Value {
    let text = std::fs::read_to_string(path).unwrap_or_default();
    parse(&text)
}

fn parse(text: &str) -> Value {
    let cfg: Value = serde_json::from_str(text.trim_start_matches('\u{feff}')).unwrap_or_default();
    let pct = match cfg.get("ui_font_percent") {
        Some(value) => value.as_f64(),
        None => cfg["font_scale"].as_f64().map(|v| (v * 100.).round_ties_even().clamp(80., 150.)),
    };
    let pct = [85, 90, 100, 110, 125, 140, 150]
        .into_iter()
        .find(|&step| pct == Some(f64::from(step)))
        .unwrap_or(100);
    let color = |key: &str| {
        cfg[key].as_str().filter(|s| {
            s.len() == 7 && s.starts_with('#') && s.as_bytes()[1..].iter().all(u8::is_ascii_hexdigit)
        })
    };
    json!({
        "ui_font_percent": pct,
        "dark_theme": cfg["dark_theme"].as_bool().unwrap_or(true),
        "language": if cfg["language"] == "en" { "en" } else { "zh" },
        "color_player1": color("color_player1").unwrap_or("#00BB00"),
        "color_player2": color("color_player2").unwrap_or("#FFFF00"),
        "show_games_without_replay": cfg["show_games_without_replay"].as_bool().unwrap_or(false),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_untrusted_values_and_reads_bom() {
        let defaults = parse("");
        let invalid = parse(r##"{"ui_font_percent":123,"language":"<script>","dark_theme":"false",
            "color_player1":"#ffzzff","color_player2":"#000000;","show_games_without_replay":1,
            "player_notes":{"test":"private"}}"##);
        assert_eq!(invalid, defaults);
        assert_eq!(defaults.as_object().unwrap().len(), 6);
        let cfg = parse("\u{feff}{\"language\":\"en\",\"ui_font_percent\":125,\"dark_theme\":false}");
        assert_eq!(cfg["language"], "en");
        assert_eq!(cfg["ui_font_percent"], 125);
        assert_eq!(cfg["dark_theme"], false);
        assert_eq!(parse(r#"{"font_scale":1.5}"#)["ui_font_percent"], 150);
    }
}