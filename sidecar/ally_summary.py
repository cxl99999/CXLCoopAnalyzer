"""Historical co-op partners. The live client only identifies players by name."""
from collections import Counter, defaultdict
from datetime import datetime
import os
from pathlib import PureWindowsPath
import re
from statistics import median

from sco_brutal_plus.difficulty import plus_level

IMMEDIATE_END_SECONDS = 5
NO_ACTIVITY_SECONDS = 30
SHORT_LOSS_SECONDS = 300
ARMY_SECONDS = 480
STATS_INTERVAL = 10
MIN_COMMANDER_SAMPLES = 5
EARLY_LEAVE = 0.90
PRIOR_GAMES = 5
CARRY_LEAVE_MIN_GAMES = 2
CARRY_LEAVE_RATE = 0.30
CARRY_RATIO = 0.75
CARRY_WINRATE_GAP = 0.10
RELIABLE_RATIO = 1.0
MEDIUM_GAMES = 3
HIGH_GAMES = 7
EXTRA = ("eapm", "redundancy", "workers6", "expansion", "afk_count", "afk_longest")
METRICS = ("army8", "kill_share", "apm", *EXTRA)
ACCOUNT_HANDLE = re.compile(r"\d+-S2-\d+-\d+", re.IGNORECASE)


def local_accounts(records, account_folder=None):
    """Discover handles independently of the names seen in each owner's replay folder."""
    handles, aliases, latest = set(), set(), {}
    if account_folder:
        for root, dirs, _ in os.walk(account_folder):
            folder = os.path.basename(root)
            if ACCOUNT_HANDLE.fullmatch(folder):
                handles.add(folder)
                dirs.clear()  # Never infer accounts from other players' bank directories.
            else:
                dirs[:] = [d for d in dirs if d.casefold() not in {"banks", "replays"}]

    for record in records:
        parts = PureWindowsPath(record.file).parent.parts
        handles.update(part for part in parts if ACCOUNT_HANDLE.fullmatch(part))
        for player in record.players[1:3]:
            handle, name = player.get("handle"), player.get("name")
            if not handle or handle not in parts or not name:
                continue
            handles.add(handle)
            aliases.add(name)
            if handle not in latest or record.date > latest[handle][0]:
                latest[handle] = (record.date, name)
    return handles, aliases, {h: name for h, (_, name) in latest.items()}


def live_partner(players, main_names):
    """The client API has only names. Resolve both human slots or abstain."""
    slots = {p.get("id"): p for p in players if p.get("id") in (1, 2)}
    if len(slots) != 2 or any(p.get("type") != "user" for p in slots.values()):
        return None, "not_coop"
    names = [str(p.get("name") or "").strip() for p in slots.values()]
    own = {n.casefold() for n in main_names if n}
    others = [name for name in names if name.casefold() not in own]
    if not all(names) or len(others) == 2:
        return None, "unknown_account"
    if not others:
        return None, "both_local"
    return others[0], "ok"


def _median(values):
    present = [v for v in values if v is not None]
    return median(present) if present else None


def _army8(record, name):
    # StatsCounter's keys are main/ally, not replay slots. Tracker samples
    # at t=0,10,20,...; never stretch a shortened series to match the clock.
    if record.accurate_length < ARMY_SECONDS:
        return None
    for stats in (record.player_stats or {}).values():
        if stats.get("name") == name:
            army = stats.get("army") or ()
            index = ARMY_SECONDS // STATS_INTERVAL
            return army[index] if len(army) > index else None
    return None


def _partner_slot(record, own_names, main_handles):
    """Check original replay slots, before any UI reordering of the two players."""
    players = record.players
    if len(players) < 3 or any(not p or not p.get("commander") or p.get("observer")
                               or p.get("type") == "computer" for p in players[1:3]):
        return None, "not_coop"
    # Quick-index records may still include Amon's computer slots.
    if any(p and not p.get("observer") and (p.get("handle") or p.get("type") == "user")
           for p in players[3:]):
        return None, "not_coop"

    def is_main(player):
        # Trust handles only when we have local handles to compare them with.
        if player.get("handle") and main_handles:
            return player["handle"] in main_handles
        return (player.get("name") or "").casefold() in own_names

    first, second = map(is_main, players[1:3])
    if first == second:
        return None, "both_local" if first else "neither_local"
    slot = 2 if first else 1
    if not players[slot].get("name"):
        return None, "unavailable"
    return slot, ""


def _exclusion(record):
    """Return a display hint, separate from whether we can identify an ally."""
    mutation = record.weekly or (record.extension and record.mutators)
    if not mutation:
        # Keep mixed regular difficulties out. Unknown Plus tiers aren't 1–6.
        level = plus_level(record)
        if level is None or (not level and tuple(record.difficulty or ()) != ("Brutal", "Brutal")):
            return "difficulty"
    seconds = record.accurate_length
    if seconds < IMMEDIATE_END_SECONDS or (
        seconds < NO_ACTIVITY_SECONDS
        and all(p.get("apm") == 0 and p.get("kills") == 0 for p in record.players[1:3])
    ):
        return "invalid"
    return ""


def _games(records, main_names, main_handles, replay_partners=None):
    own_names = {n.casefold() for n in main_names if n}
    for record in records:
        slot, reason = _partner_slot(record, own_names, main_handles)
        excluded = _exclusion(record) if slot else ""
        if replay_partners is not None and getattr(record, "hash", None):
            name = record.players[slot]["name"] if slot else None
            replay_partners[record.hash] = (name, reason, excluded)
        if not slot or excluded:
            continue
        player = record.players[slot]
        name = player["name"]
        kills = player.get("kills")
        other = record.players[3 - slot].get("kills")
        total = kills + other if kills is not None and other is not None else 0
        details = player.get("performance") or {}
        # Leave times refer to the original slots. A local recording can stop
        # with its owner, so the timing of a defeat cannot establish its cause.
        departures = {}
        for message in record.messages or ():
            if message.get("text") != "*has left the game*":
                continue
            who, t = message.get("player"), message.get("time")
            if who in (1, 2) and isinstance(t, (int, float)):
                departures[who] = min(t, departures.get(who, t))
        ally_time = departures.get(slot, float("inf"))
        local_time = departures.get(3 - slot)
        short_loss = (record.result == "Defeat" and record.accurate_length <= SHORT_LOSS_SECONDS
                      and local_time is not None and local_time <= ally_time)
        yield dict(name=name, date=record.date, commander=player.get("commander"),
                   won=record.result == "Victory", left=ally_time < record.accurate_length * EARLY_LEAVE,
                   short_loss=short_loss, apm=player.get("apm"),
                   army8=_army8(record, name), kill_share=kills / total if total else None,
                   extended=bool(details.get("version")), **{k: details.get(k) for k in EXTRA})


def _verdict(n, wins, left, army, apm, p0):
    # Compare the signed gap directly. Round only floating-point noise at
    # strict cutoffs (e.g. 0.70 vs 0.80 - 0.10).
    gap = round((wins + PRIOR_GAMES * p0) / (n + PRIOR_GAMES) - p0, 12)
    if ((n >= CARRY_LEAVE_MIN_GAMES and left / n >= CARRY_LEAVE_RATE)
            or any(v is not None and v < CARRY_RATIO for v in (army, apm))
            or gap < -CARRY_WINRATE_GAP):
        return "carry"
    if (not left and gap >= 0
            and all(v is not None and v >= RELIABLE_RATIO for v in (army, apm))):
        return "reliable"
    return "normal"


class AllyIndex:
    """Rebuild with the replay cache. A live lookup only scans one partner."""

    def __init__(self, records, main_names, main_handles=None):
        self.games = defaultdict(list)
        self._own_names = {n.casefold() for n in main_names if n}
        self._main_handles = main_handles
        self._replay_partners = {}
        by_commander = defaultdict(list)
        rows = list(_games(records, main_names, main_handles, self._replay_partners))
        self._known = {name.casefold() for name, _, _ in self._replay_partners.values() if name}
        self.p0 = sum(row["won"] for row in rows) / len(rows) if rows else None
        for row in rows:
            self.games[row["name"].casefold()].append(row)
            by_commander[row["commander"]].append(row)

        overall = {key: _median(r[key] for r in rows) for key in METRICS}
        for commander, group in by_commander.items():
            baselines = overall.copy()
            for key in METRICS:
                values = [r[key] for r in group if r[key] is not None]
                if commander and key != "apm" and len(values) >= MIN_COMMANDER_SAMPLES:
                    baselines[key] = median(values)
            for row in group:
                for key, base in baselines.items():
                    value = row[key]
                    row[key + "_rel"] = value / base if value is not None and base else None

    def replay_partner(self, replay_hash):
        return self._replay_partners.get(replay_hash)

    def archived_partner(self, record):
        # Use the original slots for identification only. Never add archived metrics.
        slot, reason = _partner_slot(record, self._own_names, self._main_handles)
        return (record.players[slot]["name"] if slot else None, reason, "archived")

    def summary(self, name, note=""):
        rows = self.games.get(name.casefold(), ())
        n = len(rows)
        out = dict(name=name, n=n, note=note or "")
        if not n:
            if name.casefold() in self._known:
                out["known"] = True
            return out
        wins = sum(r["won"] for r in rows)
        left = sum(r["left"] for r in rows)
        command = Counter(r["commander"] for r in rows if r["commander"])
        try:
            last = datetime.strptime(max(r["date"] for r in rows), "%Y:%m:%d:%H:%M:%S")
            days = max(0, (datetime.now() - last).days)
        except (TypeError, ValueError):
            days = None
        for key in ("army8", "army8_rel", "apm", "apm_rel", "kill_share_rel"):
            out[key] = _median(r[key] for r in rows)
        performance = None
        extended = [r for r in rows if r["extended"]]
        if extended:
            performance = {"n": len(extended)}
            for metric in EXTRA:
                for key in (metric, metric + "_rel"):
                    performance[key] = _median(r[key] for r in extended)
        out.update(wins=wins, left=left, short_losses=sum(r["short_loss"] for r in rows),
                   days=days, performance=performance,
                   common=[[cmd, count] for cmd, count in command.most_common(2)],
                   confidence="high" if n >= HIGH_GAMES else "medium" if n >= MEDIUM_GAMES else "low",
                   verdict=_verdict(n, wins, left, out["army8_rel"], out["apm_rel"], self.p0))
        return out
