"""Historical co-op partners. The live client only identifies players by name."""
from collections import Counter, defaultdict
from datetime import datetime
from math import fsum
import os
from pathlib import PureWindowsPath
import re
from statistics import fmean, median

from sco_brutal_plus.difficulty import plus_level

IMMEDIATE_END_SECONDS = 5
NO_ACTIVITY_SECONDS = 30
SHORT_LOSS_SECONDS = 300
ARMY_SECONDS = 480
LEVEL_CUTS = (0.30, 0.44, 0.56, 0.68)
OBJECTIVES = frozenset(("shuttles", "deadofnight", "voidrifts", "propagators",
                        "voidreanimators", "hfts", "tus", "killbots", "turkey",
                        "minesweeper", "missilecommand"))
STATS_INTERVAL = 10
MIN_COMMANDER_SAMPLES = 5
EPM_NORM_PRIOR = 3
EPM_NORM_MIN_PARTNERS = 10
COMPARISON_MIN_PARTNERS = 3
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


def local_accounts(records, account_folder=None, marked=(), excluded=()):
    """Discover handles independently of the names seen in each owner's replay folder.

    A folder for an account proves only that it once signed in on this PC, so the user can
    name accounts that are not theirs (excluded). An explicit mark wins over an exclusion.
    """
    handles, aliases, latest = set(marked), set(), {}
    excluded = set(excluded) - handles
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
            if not handle or not name or handle in excluded or (handle not in parts and handle not in marked):
                continue
            handles.add(handle)
            aliases.add(name)
            if handle not in latest or record.date > latest[handle][0]:
                latest[handle] = (record.date, name)
    return handles - excluded, aliases, {h: name for h, (_, name) in latest.items()}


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
    seconds = getattr(record, "accurate_length", None)
    if seconds is None or seconds < IMMEDIATE_END_SECONDS or (
        seconds < NO_ACTIVITY_SECONDS
        and all(p.get("apm") == 0 and p.get("kills") == 0 for p in record.players[1:3])
    ):
        return "invalid"
    return ""


def _share(ally, own):
    if ally is None or own is None or ally + own <= 0:
        return None
    return ally / (ally + own)


def _objectives(icons):
    if not isinstance(icons, dict):
        return 0
    return sum(v for k, v in icons.items() if k in OBJECTIVES and isinstance(v, (int, float)))


def _contribution(row, adjustment):
    parts = []
    kills = row["kill_share"]
    if kills is not None:
        parts.append((0.5, min(1, max(0, kills - adjustment))))
    army = _share(row["army8"], row["own_army8"])
    if army is not None:
        parts.append((0.3, army))
    ally, own = _objectives(row["icons"]), _objectives(row["own_icons"])
    if ally + own >= 3:
        parts.append((0.2, _share(ally, own)))
    if not parts:
        return None
    return sum(w * v for w, v in parts) / sum(w for w, _ in parts)


def _level(value):
    return 1 + sum(value >= cut for cut in LEVEL_CUTS)


def _has_epm(row, key="eapm"):
    return row[key] is not None and (row.get("length") or 0) > 0


def _weighted_epm(rows, key="eapm"):
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0][key]
    return fsum(r[key] * r["length"] for r in rows) / fsum(r["length"] for r in rows)


def _partner_epms(rows):
    # One value per partner, regardless of how often they played.
    groups = defaultdict(list)
    for row in rows:
        if row["commander"] and _has_epm(row):
            groups[row["partner"]].append(row)
    return {key: _weighted_epm(group) for key, group in groups.items()}


def _partner_kill_shares(rows):
    totals = defaultdict(lambda: [0, 0])
    for row in rows:
        if row["kill_share"] is not None:
            kills = totals[row["partner"]]
            kills[0] += row["ally_kills"]
            kills[1] += row["own_kills"]
    return [_share(ally, own) for ally, own in totals.values()]


def _games(records, main_names, main_handles, replay_partners=None, replay_handles=None):
    own_names = {n.casefold() for n in main_names if n}
    for record in records:
        slot, reason = _partner_slot(record, own_names, main_handles)
        excluded = _exclusion(record) if slot else ""
        if replay_partners is not None and getattr(record, "hash", None):
            name = record.players[slot]["name"] if slot else None
            replay_partners[record.hash] = (name, reason, excluded)
            if replay_handles is not None and slot:
                replay_handles[record.hash] = record.players[slot].get("handle") or None
        if not slot or excluded:
            continue
        player = record.players[slot]
        name = player["name"]
        own = record.players[3 - slot]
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
                   army8=_army8(record, name), kill_share=_share(player.get("kills"), own.get("kills")),
                   ally_kills=player.get("kills"), own_kills=own.get("kills"),
                   partner=player.get("handle") or name, length=record.accurate_length,
                   own_commander=own.get("commander"), own_army8=_army8(record, own.get("name")),
                   own_epm=(own.get("performance") or {}).get("eapm"),
                   icons=player.get("icons") or {}, own_icons=own.get("icons") or {},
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
    """Keep name-based history and handle-based comparison inputs separate."""

    def __init__(self, records, main_names, main_handles=None):
        self.games = defaultdict(list)
        self._partners = defaultdict(list)
        self._own_names = {n.casefold() for n in main_names if n}
        self._main_handles = main_handles
        self._replay_partners = {}
        self._replay_handles = {}
        by_commander = defaultdict(list)
        self._own_games = defaultdict(list)
        rows = list(_games(records, main_names, main_handles, self._replay_partners, self._replay_handles))
        self._known = {name.casefold() for name, _, _ in self._replay_partners.values() if name}
        self.p0 = sum(row["won"] for row in rows) / len(rows) if rows else None
        for row in rows:
            self.games[row["name"].casefold()].append(row)
            self._partners[row["partner"]].append(row)
            by_commander[row["commander"]].append(row)
            if row["own_commander"]:
                self._own_games[row["own_commander"]].append(row)

        self._epm_all = _partner_epms(rows)
        self._epm_by_commander = {c: _partner_epms(group) for c, group in by_commander.items() if c}
        self._kill_shares = {c: _partner_kill_shares(group) for c, group in by_commander.items()}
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

    def replay_handle(self, replay_hash):
        return self._replay_handles.get(replay_hash)

    def archived_partner(self, record):
        # Use the original slots for identification only. Never add archived metrics.
        slot, reason = _partner_slot(record, self._own_names, self._main_handles)
        return (record.players[slot]["name"] if slot else None, reason, "archived")

    def archived_handle(self, record):
        slot, _ = _partner_slot(record, self._own_names, self._main_handles)
        return (record.players[slot].get("handle") or None) if slot else None

    def _relative(self, partner):
        """Compute one comparison on demand. Only the global mean includes this partner."""
        overall = []
        ally, own = defaultdict(list), defaultdict(list)
        for key, games in self._partners.items():
            for g in games:
                kills = g["kill_share"]
                if kills is None:
                    continue
                overall.append(kills)
                if key != partner:
                    ally[g["commander"]].append(kills)
                    own[g["own_commander"]].append(kills)
        mu = fmean(overall) if overall else 0.0

        def effects(groups):
            return {c: len(v) / (len(v) + 10) * (fmean(v) - mu) for c, v in groups.items()}

        a, m = effects(ally), effects(own)
        weighted = []
        for row in self._partners.get(partner, ()):
            adj = a.get(row["commander"], 0.0) + m.get(row["own_commander"], 0.0)
            value = _contribution(row, adj)
            if value is not None:
                weighted.append((min(1.0, max(0.1, row["length"] / 600)), value))
        if not weighted:
            return None, 0, 0.0
        value = (sum(w * v for w, v in weighted) + 0.5) / (sum(w for w, _ in weighted) + 1.0)
        # The neutral prior is not evidence. Accumulate short games accurately at the cutoffs.
        return value, len(weighted), fsum(w for w, _ in weighted)

    def _overall_epm(self, excluded=()):
        pool = [v for key, v in self._epm_all.items() if key not in excluded]
        return median(pool) if len(pool) >= EPM_NORM_MIN_PARTNERS else None

    def _commander_epm(self, commander, overall, excluded=()):
        group = self._epm_by_commander.get(commander, {})
        values = [v for key, v in group.items() if key not in excluded]
        k = len(values)
        if not k or overall is None:
            return overall, k
        norm = (k * median(values) + EPM_NORM_PRIOR * overall) / (k + EPM_NORM_PRIOR)
        return norm, k

    def _card_epm(self, rows, partners):
        usable = [r for r in rows if _has_epm(r)]
        if not usable:
            return None, None
        ally_epm = _weighted_epm(usable)
        overall = self._overall_epm(partners)
        if overall is None:
            return ally_epm, None
        norms = {c: self._commander_epm(c, overall, partners)[0] for c in {r["commander"] for r in usable}}
        reference = fsum(norms[r["commander"]] * r["length"] for r in usable)
        return ally_epm, reference / fsum(r["length"] for r in usable)

    def self_comparison(self):
        """Compare each local commander against all partners in this index."""
        overall = self._overall_epm()
        result = []
        for commander, games in self._own_games.items():
            kills = [r for r in games if r["kill_share"] is not None]
            shares = self._kill_shares.get(commander, ())
            norm, count = self._commander_epm(commander, overall)
            result.append(dict(
                commander=commander, games=len(games),
                kill_share=_share(sum(r["own_kills"] for r in kills), sum(r["ally_kills"] for r in kills)),
                ally_kill_share=median(shares) if len(shares) >= COMPARISON_MIN_PARTNERS else None,
                ally_partners=len(shares),
                epm=_weighted_epm([r for r in games if _has_epm(r, "own_epm")], "own_epm"),
                epm_norm=norm if count >= COMPARISON_MIN_PARTNERS else None,
                norm_partners=count,
            ))
        return result

    def summary(self, name, note="", handle=None):
        rows = self.games.get(name.casefold(), ())
        n = len(rows)
        out = dict(name=name, n=n, note=note or "", level=None, level_games=0, level_confidence=None,
                   ally_epm=None, epm_norm=None)
        if not n:
            if name.casefold() in self._known:
                out["known"] = True
            return out
        # Match the history shown by this name-based card. An archive-only
        # alias adds no samples and must not change a unique current comparison.
        # With several contributing accounts only a replay can disambiguate.
        partners = {r["partner"] for r in rows}
        partner = next(iter(partners)) if len(partners) == 1 else (handle if handle in partners else None)
        if partner is not None:
            value, count, effective = self._relative(partner)
            if count:
                out.update(level=_level(value), level_games=count,
                           level_confidence="low" if effective < 3 else "medium" if effective < 7 else "high")
        # Pool counts only on the compact card. Per-game shares still drive level and commander comparisons.
        games_with_kills = [r for r in rows if r["kill_share"] is not None]
        out["kill_share"] = _share(sum(r["ally_kills"] for r in games_with_kills),
                                   sum(r["own_kills"] for r in games_with_kills))
        out["ally_epm"], out["epm_norm"] = self._card_epm(rows, partners)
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
