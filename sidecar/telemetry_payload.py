"""API v1 projections. No networking, parsing replays or serializing source objects."""
from datetime import datetime, timedelta, timezone
import os
import re

from SCOFunctions.performance_metrics import PERFORMANCE_VERSION
from sco_brutal_plus import difficulty, match_groups, replay_library
from sco_brutal_plus.branding import VERSION
from sco_brutal_plus.database import cooperative, normalized
from sco_brutal_plus.match_groups import saved_game_version
from sco_brutal_plus.replay_factors import RETRY_NAMES


_HANDLE = re.compile(r"[0-9]-S2-[0-9]-[0-9]{1,12}")
_HASH = re.compile(r"[0-9a-f]{32}")
_DATE = re.compile(r"[0-9]{4}(?::[0-9]{2}){5}")
_REGIONS = {"1": "NA", "2": "EU", "3": "KR", "5": "CN"}
_RACES = {"Terran": "Terran", "Zerg": "Zerg", "Protoss": "Protoss",
          "人类": "Terran", "异虫": "Zerg", "星灵": "Protoss"}
_PLACEHOLDERS = {"to be filled by oem", "system product name", "system manufacturer",
                 "default string", "unknown", "none", "oem", "not applicable", "not specified",
                 "not available", "invalid", "na"}
# Version of the fields below. Raise it when cached data allows a richer summary, so that
# telemetry.py sends each finished match once more. 1: uploads that predate this number.
FIELD_VERSION = 2
# Only counters of map and mutator targets. The other icons are commander abilities or text.
OBJECTIVES = ("shuttles", "deadofnight", "voidrifts", "propagators", "voidreanimators", "hfts",
              "tus", "killbots", "turkey", "minesweeper", "missilecommand")
_LEFT = "*has left the game*"  # added by ReplayAnalysis from the leave event
_LEFT_EARLY_SECONDS = 5
_HOTKEYS = ("show/hide", "show", "hide", "newer", "older", "winrates")


def _game_name(value, limit=64):
    # Match the worker's JS string.length limit (UTF-16 code units).
    if not isinstance(value, str) or not value or len(value) > limit:
        return None
    try:
        if value.isascii() or len(value.encode("utf-16-le")) <= 2 * limit:
            return value
    except UnicodeError:
        pass
    return None


def _text(value, limit):
    if not isinstance(value, str) or any(c in value for c in ("\\", "/", "\n", "\r", "\0")):
        return None
    return _game_name(value, limit)


def _device_text(value, limit):
    value = _text(value, limit)
    for key in ("USERNAME", "COMPUTERNAME"):
        if value and os.getenv(key) and os.environ[key].casefold() in value.casefold():
            return None
    return value


def _machine_name(value):
    value = _device_text(value, 128)
    if not value:
        return None
    label = value.strip()
    if not label or " ".join(label.casefold().replace(".", "").split()) in _PLACEHOLDERS:
        return None
    return label


def _int(value, lo, hi):
    return value if type(value) is int and lo <= value <= hi else None


def _bool(value):
    return value if type(value) is bool else None


def _present(**fields):
    return {k: v for k, v in fields.items() if v is not None}


def _hardware(raw):
    """Allow only API fields, even for data coming from the native host."""
    os_info = raw.get("os") or {}
    os_fields = _present(name=_device_text(os_info.get("name"), 32),
                         version=_device_text(os_info.get("version"), 32),
                         build=_int(os_info.get("build"), 0, 10_000_000),
                         arch=_device_text(os_info.get("arch"), 16),
                         locale=_device_text(os_info.get("locale"), 16))
    displays = []
    for d in (raw.get("displays") or [])[:8]:
        if isinstance(d, dict):
            display = _present(width=_int(d.get("width"), 1, 100000),
                               height=_int(d.get("height"), 1, 100000),
                               scale=_int(d.get("scale"), 50, 1000),
                               primary=_bool(d.get("primary")), overlay=_bool(d.get("overlay")))
            if display:
                displays.append(display)
    m = raw.get("machine") or {}
    gpu = [name for g in (m.get("gpu") or [])[:4] if (name := _machine_name(g))]
    machine = _present(manufacturer=_machine_name(m.get("manufacturer")),
                       model=_machine_name(m.get("model")), cpu=_machine_name(m.get("cpu")),
                       gpu=gpu or None, ram_gb=_int(m.get("ram_gb"), 0, 4096))
    out = _present(os=os_fields or None, webview2=_text(raw.get("webview2"), 32),
                   displays=displays or None, machine=machine or None)
    for block, names in (("perf", ("first_frame_ms", "sidecar_ready_ms")),
                         ("errors", ("sidecar_start_failed", "sidecar_rpc_failed"))):
        data = raw.get(block) or {}
        values = {k: data[k] for k in names if _int(data.get(k), 0, 2**53 - 1) is not None}
        if values:
            out[block] = values
    return out


def _records(analysis):
    # The Games projection keeps distinct hashes in _match_members. Never use
    # another folder's stale projection while the library is being rebuilt.
    if getattr(analysis, "_match_stamp", None):
        by_hash = {r.hash: r for r in analysis._match_members}
    elif store := getattr(analysis, "_current_database", None):
        # A queue wake-up can precede the first get_games or follow an import.
        # Mirror the library's in-memory history filter without rebuilding groups.
        prefix = normalized(store.root).rstrip(os.sep) + os.sep
        with store.records_lock:
            history = tuple(store.records.values())
        by_hash = {r.hash: r for r in history if cooperative(r) and normalized(r.file).startswith(prefix)}
    else:
        by_hash = {}
    by_hash.update((r.hash, r) for r in analysis.ReplayDataAll)
    return by_hash.values()


def _accounts(analysis):
    # Only the engine's positively identified handles. Never promote a
    # partner to owner because they share the same display name.
    handles = sorted(h for h in analysis.main_handles if isinstance(h, str) and _HANDLE.fullmatch(h))[:32]
    aliases = {h: {} for h in handles}
    for r in _records(analysis):
        for p in r.players[1:3]:
            names = aliases.get(p.get("handle"))
            if names is not None and p.get("name"):
                # Preserve the latest position even when that alias must be
                # withheld. An older name must not silently become the current one.
                name = _game_name(p["name"])
                names[name] = max(r.date, names.get(name, ""))
    result = []
    for handle, names in aliases.items():
        ordered = sorted(names, key=names.get, reverse=True)
        result.append(_present(handle=handle, name=ordered[0] if ordered else None,
                               past_names=[n for n in ordered[1:] if n][:16], region=_REGIONS.get(handle[0])))
    return result


def device(engine, hardware):
    settings, a = engine.settings, engine.analysis
    usage = {
        "hotkeys_set": sum(bool(settings.get("hotkey_" + key)) for key in _HOTKEYS),
        "replays_local": len(a.ReplayDataAll),
        "full_analysis_done": sum(bool(r.full_analysis) for r in a.ReplayDataAll),
    }
    for field, key in (("dark_theme", "dark_theme"), ("minimize_to_tray", "minimize_to_tray"),
                       ("start_with_windows", "start_with_windows"), ("auto_backfill", "auto_backfill_kills"),
                       ("overlay_scale_auto", "overlay_scale_auto"), ("click_through", "overlay_click_through"),
                       ("hide_masteries", "hide_overlay_masteries"), ("show_ally_summary", "show_player_winrates")):
        if type(settings.get(key)) is bool:
            usage[field] = settings[key]
    for field, key in (("font_percent", "ui_font_percent"), ("overlay_scale", "overlay_scale")):
        if type(settings.get(key)) is int:
            usage[field] = settings[key]
    opacity = settings.get("overlay_opacity")
    if type(opacity) in (int, float) and 0 <= opacity <= 1:
        usage["overlay_opacity"] = round(100 * opacity)
    lang = "zh" if settings.get("language") == "zh" else "en"
    return {"app": {"version": VERSION, "language": lang}, **_hardware(hardware or {}),
            "usage": usage, "accounts": _accounts(a)}


def _left(r, slot):
    """Second at which this player left, or None if they stayed to the end of the recording.

    A player can type the same words. The last one counts: nobody can chat after leaving.
    """
    times = [m["time"] for m in r.messages or () if isinstance(m, dict) and m.get("text") == _LEFT
             and m.get("player") == slot and type(m.get("time")) in (int, float) and m["time"] >= 0]
    return round(max(times)) if times and max(times) < r.accurate_length - _LEFT_EARLY_SECONDS else None


def _contribution(r, slot):
    """Numbers already in the analysis cache. Nothing here reads a replay again."""
    from ally_summary import _army8
    p, perf = r.players[slot], r.players[slot]["performance"]
    icons = p.get("icons")
    icons = icons if isinstance(icons, dict) else {}
    objectives = {k: icons[k] for k in OBJECTIVES if _int(icons.get(k), 0, 100_000) is not None}
    army = None
    # The army series is stored by name, so it is ambiguous when both players share one.
    if p.get("name") != r.players[3 - slot].get("name"):
        try:
            army = _army8(r, p.get("name"))
        except (AttributeError, KeyError, TypeError):
            pass  # A malformed series costs this one number, not the whole match.
    longest = perf.get("afk_longest")
    out = _present(objectives=objectives or None,
                   army_8m=round(army) if type(army) in (int, float) and 0 <= army <= 1_000_000 else None,
                   afk_longest_s=round(longest) if type(longest) in (int, float) and 0 <= longest <= 86400 else None,
                   afk_count=_int(perf.get("afk_count"), 0, 10_000))
    out["left_s"] = _left(r, slot)  # null is an answer here: the player stayed
    return out


def _player(r, slot, owners, full):
    from SCOFunctions.SC2Dictionaries import CommanderMastery
    p = r.players[slot]
    handle = p.get("handle")
    if (not _HANDLE.fullmatch(handle or "") or p.get("commander") not in CommanderMastery
            or p.get("observer") or p.get("type") in ("computer", "ai")
            or p.get("pid", slot) != slot):
        return None
    data = _present(slot=slot, handle=handle, name=_game_name(p.get("name")), uploader=handle in owners,
                    commander=p["commander"], commander_level=_int(p.get("commander_level"), 0, 100),
                    prestige=_int(p.get("prestige"), 0, 3), apm=_int(p.get("apm"), 0, 100000),
                    kills=_int(p.get("kills"), 0, 10000000))
    masteries = p.get("masteries")
    if isinstance(masteries, (list, tuple)) and len(masteries) == 6 and all(
            _int(v, 0, 200) is not None for v in masteries):
        from SCOFunctions.MassReplayAnalysis import get_masterises
        data["masteries"] = get_masterises(r, slot)
    if full:
        perf = p["performance"]
        # The cache stores longest AFK, not total idle seconds. Do not alias it to idle_s.
        metrics = {}
        for dst, key in (("eapm", "eapm"), ("redundancy", "redundancy"),
                         ("workers_6m", "workers6"), ("expansion_s", "expansion")):
            v = perf.get(key)
            if type(v) in (int, float) and 0 <= v <= (1 if dst == "redundancy" else 1e6):
                metrics[dst] = v
        if metrics:
            data["metrics"] = metrics
        data.update(_contribution(r, slot))
    return data


def _match(engine, r, local, proofs, offset, latest):
    from SCOFunctions.SC2Dictionaries import bonus_objectives, Mutators, UnitCompDict

    # SCO stores only isBlizzard records but doesn't retain that flag in old caches.
    # Also require an exact official map key, not a display-name substring.
    if (not cooperative(r) or not getattr(r, "isBlizzard", True) or r.map_name not in bonus_objectives
            or not _HASH.fullmatch(r.hash or "") or not _DATE.fullmatch(r.date)
            or r.result not in ("Victory", "Defeat") or not (0 <= r.accurate_length <= 86400)
            or any(p and p.get("observer") for p in r.players)):
        return None
    date = datetime.fromisoformat(r.date[:10].replace(":", "-") + "T" + r.date[11:])
    if not datetime(2015, 1, 1) <= date - timedelta(minutes=offset) <= latest:
        return None
    # A v1 "full" match must contain both kill data and the current analysis,
    # so old complete-but-pre-metrics caches remain eligible for a later upgrade.
    full = bool(r.hash in local and r.full_analysis and all(
        p.get("kills") is not None and (p.get("performance") or {}).get("version") == PERFORMANCE_VERSION
        for p in r.players[1:3]))
    players = [_player(r, slot, engine.analysis.main_handles, full) for slot in (1, 2)]
    if not all(players):
        return None
    mutators = [m for m in r.mutators or () if m in Mutators or m in RETRY_NAMES][:16]
    title = engine.weekly_signatures.get((r.map_name, frozenset(mutators))) if r.weekly else None
    proof = proofs.get(r.hash)
    game_version = saved_game_version(proof) if isinstance(proof, dict) else None
    result = _present(replay_hash=r.hash, fv=FIELD_VERSION, match_key=proof["key"] if match_groups.valid(proof) else None,
                      date_local=date.isoformat(), utc_offset_min=offset,
                      map=r.map_name, result=r.result, length_s=round(r.accurate_length),
                      region=r.region if r.region in ("NA", "EU", "KR", "CN", "PTR") else None,
                      game_version=_text(game_version, 32), brutal_plus=difficulty.plus_level(r),
                      weekly=bool(r.weekly), weekly_title=_text(title, 96),
                      custom_mutation=bool(r.extension and not r.weekly), mutators=mutators,
                      enemy_race=_RACES.get(r.enemy_race), enemy_comp=r.comp if r.comp in UnitCompDict else None,
                      full_analysis=full, players=players)
    if r.difficulty and len(r.difficulty) == 2:
        result["difficulty"] = [d if d in ("Casual", "Normal", "Hard", "Brutal") else None for d in r.difficulty]
    if r.hash in local and r.full_analysis and isinstance(r.bonus, (list, tuple)):
        total = bonus_objectives[r.map_name]
        if len(r.bonus) <= total:
            result.update(bonus_done=len(r.bonus), bonus_total=total)
    return result


def matches(engine):
    a = engine.analysis
    if a is None:
        return []
    # The evidence cache is independent of the Games projection, which can
    # still be rebuilding at startup. Never read replay bytes for uploads.
    proofs = replay_library.evidence(a).records
    local = {r.hash for r in a.ReplayDataAll}
    now = datetime.now(timezone.utc)
    offset = int(now.astimezone().utcoffset().total_seconds() / 60)
    latest = now.replace(tzinfo=None) + timedelta(days=2)
    out = []
    for r in _records(a):
        try:
            row = _match(engine, r, local, proofs, offset, latest)
        except (TypeError, KeyError, AttributeError, IndexError, ValueError, OverflowError):
            continue  # One malformed legacy record must not block the rest of the library.
        if row:
            out.append(row)
    return out
