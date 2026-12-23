"""Rows of the Players page: one row per game account (handle), not per name.

A player who changes their name keeps the handle, so grouping by name splits one person into
several rows, and two different people who share a name end up in one. Records without a handle
(very old or partial ones) can only be grouped by name.
"""
import statistics

NAME_KEY = "name:"


def _stats():
    # wins, losses, apm, commanders, kill shares, newest date
    return {"wins": 0, "losses": 0, "apm": [], "commanders": [], "kills": [], "last_date": ""}


def _add(stats, replay, player, total_kills):
    stats["wins" if replay.result == "Victory" else "losses"] += 1
    if replay.date > stats["last_date"]:
        stats["last_date"] = replay.date
    stats["apm"].append(player.get("apm") or 0)
    stats["commanders"].append(player.get("commander") or "")
    if total_kills > 0:
        stats["kills"].append((player.get("kills") or 0) / total_kills)


def _summary(stats):
    games = stats["wins"] + stats["losses"]
    commander, frequency = "", 0.0
    if stats["commanders"]:
        commander = statistics.mode(stats["commanders"])
        frequency = stats["commanders"].count(commander) / len(stats["commanders"])
    return {
        "wins": stats["wins"],
        "losses": stats["losses"],
        "total": games,
        "winrate": stats["wins"] / games if games else 0.0,
        "apm": float(statistics.median(stats["apm"])) if stats["apm"] else 0.0,
        "commander": str(commander or ""),
        "frequency": float(frequency if commander else 0.0),
        "kills": float(statistics.median(stats["kills"])) if stats["kills"] else 0.0,
        "last_date": stats["last_date"],
    }


def collect(records):
    """{row key: {"handle", "total": stats, "names": {name: stats}}} in first-seen order."""
    rows = {}
    for replay in records:
        players = replay.players
        total_kills = 0
        if getattr(replay, "full_analysis", False):
            total_kills = (players[1].get("kills") or 0) + (players[2].get("kills") or 0)
        for slot in (1, 2):
            player = players[slot]
            name = str(player.get("name") or "")
            handle = str(player.get("handle") or "")
            key = handle or NAME_KEY + name
            row = rows.get(key)
            if row is None:
                row = rows[key] = {"handle": handle, "total": _stats(), "names": {}}
            _add(row["total"], replay, player, total_kills)
            _add(row["names"].setdefault(name, _stats()), replay, player, total_kills)
    return rows


def build(records, main_handles=(), main_names=(), marked=(), notes=None):
    """Rows for the page, most wins first. The newest name is the display name."""
    notes = notes or {}
    main_handles, main_names, marked = set(main_handles), set(main_names), set(marked)
    out = []
    for key, row in collect(records).items():
        names = sorted(({"name": name, **_summary(stats)} for name, stats in row["names"].items()),
                       key=lambda item: item["last_date"], reverse=True)
        name = names[0]["name"]
        handle = row["handle"]
        # Handles decide whenever this PC's handles are known. A name alone proves nothing: other
        # players can carry a name one of the local accounts has used.
        if handle and main_handles:
            is_main = handle in main_handles
        else:
            is_main = any(item["name"] in main_names for item in names)
        # A note written under an earlier name stays visible after the player renames.
        note_name = next((item["name"] for item in names if str(notes.get(item["name"]) or "").strip()), name)
        out.append({
            "key": key,
            "name": name,
            "handle": handle,
            "is_main": is_main,
            "marked_own": bool(handle) and handle in marked,
            **_summary(row["total"]),
            "note": str(notes.get(note_name) or "").strip(),
            "note_name": note_name,
            "names": names,
        })
    out.sort(key=lambda item: item["wins"], reverse=True)
    for index, item in enumerate(out, start=1):
        item["index"] = index
    return out


def exclusive_names(records, handle):
    """Names that only this handle has ever used. A note under one of them can only be about it."""
    if not handle:
        return set()
    mine, others = set(), set()
    for replay in records:
        for slot in (1, 2):
            player = replay.players[slot]
            name = str(player.get("name") or "")
            (mine if str(player.get("handle") or "") == handle else others).add(name)
    return mine - others
