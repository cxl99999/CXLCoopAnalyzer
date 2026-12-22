//! Whitelist only the fields needed before the main WebView paints.
use serde_json::{json, Value};
use std::path::Path;

pub fn load(path: &Path, test_mode: bool) -> Value {
    let text = std::fs::read_to_string(path).unwrap_or_default();
    let mut initial = parse(&text);
    if test_mode && std::env::var("CXL_LANGUAGE_PROMPT").as_deref() != Ok("1") {
        initial["language_chosen"] = json!(true);
    }
    initial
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
    // Older installations (including v35) stored the language without a flag.
    let saved = matches!(cfg["language"].as_str(), Some("zh" | "en"));
    let chosen = saved && cfg.get("language_chosen").is_none_or(|value| value.as_bool() == Some(true));
    json!({
        "ui_font_percent": pct,
        "dark_theme": cfg["dark_theme"].as_bool().unwrap_or(true),
        "language": if cfg["language"] == "zh" { "zh" } else { "en" },
        "language_chosen": chosen,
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
        assert_eq!(defaults.as_object().unwrap().len(), 7);
        let cfg = parse("\u{feff}{\"language\":\"en\",\"ui_font_percent\":125,\"dark_theme\":false}");
        assert_eq!(cfg["language"], "en");
        assert_eq!(cfg["ui_font_percent"], 125);
        assert_eq!(cfg["dark_theme"], false);
        assert_eq!(parse(r#"{"font_scale":1.5}"#)["ui_font_percent"], 150);
    }

    #[test]
    fn first_frame_distinguishes_legacy_language_from_an_unfinished_choice() {
        for text in ["", "{}", r#"{"language":"invalid","language_chosen":true}"#] {
            let cfg = parse(text);
            assert_eq!(cfg["language"], "en");
            assert_eq!(cfg["language_chosen"], false);
        }
        for lang in ["en", "zh"] {
            let old = parse(&json!({"language":lang}).to_string());
            assert_eq!(old["language"], lang);
            assert_eq!(old["language_chosen"], true);
            let pending = parse(&json!({"language":lang,"language_chosen":false}).to_string());
            assert_eq!(pending["language"], lang);
            assert_eq!(pending["language_chosen"], false);
        }
    }
}
