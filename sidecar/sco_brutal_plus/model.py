"""Session and confirmation logic, independent of Qt and image recognition."""
from dataclasses import dataclass, field
import math
import time


@dataclass
class SessionState:
    selected: tuple = ()
    source: str = ''
    manual: bool = False
    generation: int = 0
    pending: tuple = ()
    pending_count: int = 0
    active: bool = False
    last_time: float | None = None
    identity: tuple = ()

    def clear(self):
        self.selected = ()
        self.source = ''
        self.manual = False
        self.pending = ()
        self.pending_count = 0
        self.generation += 1

    def update_game(self, info):
        """Return True at a confirmed boundary; unavailable API never invents one."""
        if not isinstance(info, dict) or 'displayTime' not in info:
            return False
        try:
            current = float(info['displayTime'])
        except (TypeError, ValueError):
            return False
        players = info.get('players', [])
        identity = tuple(sorted((str(p.get('id', '')), p.get('name', '')) for p in players))
        active = current > 0 and len(players) > 2
        boundary = ((self.active and not active)
                    or (active and self.last_time is not None and current + 2 < self.last_time)
                    or (self.active and active and identity != self.identity))
        # Selection made before entering a game is intentional, so preserve it on first observation.
        if boundary:
            self.clear()
        self.active = active
        self.last_time = current
        self.identity = identity
        return boundary

    def choose(self, names, source='手动选择'):
        self.selected = tuple(dict.fromkeys(names))
        self.source = source
        self.manual = True
        self.pending = ()
        self.pending_count = 0
        self.generation += 1

    def observe(self, names, generation, required=2):
        """Only accept the same nonempty set in consecutive current-session samples."""
        if generation != self.generation or self.manual:
            return False
        signature = tuple(sorted(set(names)))
        if not signature or (self.selected and not set(signature) > set(self.selected)):
            self.pending = ()
            self.pending_count = 0
            return False
        if signature == self.pending:
            self.pending_count += 1
        else:
            self.pending = signature
            self.pending_count = 1
        if self.pending_count < required:
            return False
        self.selected = signature
        self.source = '图标识别（请核对）'
        return True


@dataclass
class ReplayFactorCache:
    """Hold live factors for one automatic replay result, isolated by game session.

    ``observe`` must run after SessionState has updated and accepted any current
    recognition result. ``now`` is a monotonic timestamp supplied by the caller.
    Missing API observations cannot create a cache or extend its lifetime.
    """
    ttl: float = 120.0
    factors: tuple = ()
    last_seen: float | None = None
    active: bool = False
    last_time: float | None = None
    identity: tuple = ()
    consumed: bool = False
    player_names: tuple = ()
    session_first_seen_wall: float | None = None
    last_seen_wall: float | None = None

    def _clear(self):
        self.factors = ()
        self.last_seen = None

    def observe(self, info, factors, now):
        if not isinstance(info, dict) or 'displayTime' not in info:
            return
        try:
            current = float(info['displayTime'])
        except (TypeError, ValueError):
            return
        players = info.get('players', [])
        if not math.isfinite(current) or not isinstance(players, list) or any(not isinstance(p, dict) for p in players):
            return
        identity = tuple(sorted((str(p.get('id', '')), str(p.get('name', ''))) for p in players))
        if info.get('isReplay'):
            # Watching a replay is never evidence about the live game cache.
            self._clear()
            self.active = False
            self.last_time = None
            self.identity = ()
            self.player_names = ()
            self.session_first_seen_wall = self.last_seen_wall = None
            self.consumed = False
            return
        active = current > 0 and len(players) > 2
        new_session = active and (not self.active
            or (self.last_time is not None and current + 2 < self.last_time)
            or identity != self.identity)
        if new_session:
            self._clear()
            self.consumed = False
            self.session_first_seen_wall = time.time()
        self.active = active
        self.last_time = current
        self.identity = identity
        if active and not self.consumed:
            self.last_seen_wall = time.time()
            self.player_names = tuple(str(p.get('name', '')) for p in players
                                      if p.get('type') == 'user')
            self.factors = tuple(dict.fromkeys(factors))
            self.last_seen = now
        # On the first menu observation retain the ended game's factors without
        # refreshing last_seen. The next live start clears them before reuse.

    def enrich_event(self, event, now):
        if self.last_seen is not None and not 0 <= now - self.last_seen < self.ttl:
            self._clear()
        if (not isinstance(event, dict) or not event.get('replaydata')
                or event.get('newReplay') is not True):
            return event
        try:
            brutal_plus = float(event.get('B+', 0))
        except (TypeError, ValueError):
            brutal_plus = 0
        result = event
        if (self.factors and math.isfinite(brutal_plus) and brutal_plus > 0
                and not event.get('mutators')):
            result = dict(event, mutators=list(self.factors))
        # A game result consumes this session even when it already has factors
        # or is ordinary Brutal. Repeated polling cannot re-arm the same game.
        self._clear()
        self.consumed = True
        return result
