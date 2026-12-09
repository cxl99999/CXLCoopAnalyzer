"""Persist observed factors by replay contents, independently of current/history DBs."""
from pathlib import Path
import json
import math
import os
import uuid

from .replay_factor_index import hash_replay, signature


def replay_end_time(file):
    """Use the replay's internal timestamp; copying a file changes no evidence."""
    import mpyq
    from s2protocol import versions
    with open(file, 'rb') as stream:
        archive = mpyq.MPQArchive(stream)
        details = versions.latest().decode_replay_details(archive.read_file('replay.details'))
    stamp = (details['m_timeUTC'] / 10000000) - 11644473600
    if not math.isfinite(stamp) or stamp <= 0:
        raise ValueError('Invalid internal replay time')
    return stamp


class FactorArchive:
    def __init__(self, path, allowed, log=None, end_time=None):
        self.path, self.allowed = Path(path), set(allowed) - {'Random'}
        self.log = log or (lambda message: None)
        self.end_time = end_time or replay_end_time
        self.records, self.hashes = {}, {}
        self.writable = True
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding='utf-8'))
                if data.get('version') != 1 or not isinstance(data.get('records'), dict):
                    raise ValueError('Unrecognized factor archive format')
                for key, value in data['records'].items():
                    if (not isinstance(key, str) or len(key) != 64
                            or any(c not in '0123456789abcdef' for c in key)
                            or not isinstance(value, list) or not value
                            or any(not isinstance(f, str) or f not in self.allowed for f in value)):
                        raise ValueError('Invalid replay factor record')
                self.records = data['records']
            except Exception as exc:
                self.writable = False
                self.log('Factor archive left unchanged: ' + str(exc))

    def identity(self, event):
        """Ignore claimed identities; hash an existing, stable replay file."""
        file = event.get('file')
        if not isinstance(file, str) or Path(file).suffix.lower() != '.sc2replay':
            return None
        try:
            path = Path(file)
            stamp = signature(path)
            key = os.path.normcase(os.path.abspath(file))
            cached = self.hashes.get(key)
            if cached and cached[0] == stamp:
                sha, md5 = cached[1:]
            else:
                md5, sha = hash_replay(path)
                if signature(path) != stamp:
                    return None
                self.hashes[key] = (stamp, sha, md5)
            if event.get('hash') and event['hash'] != md5:
                return None
            return sha
        except OSError:
            return None

    def save(self, identity, factors):
        if not self.writable or self.records.get(identity) == factors:
            return
        updated = dict(self.records, **{identity: factors})
        temporary = self.path.with_name(self.path.name + '.tmp-' + uuid.uuid4().hex)
        try:
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump({'version': 1, 'records': updated}, stream, ensure_ascii=False, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.records = updated
        except OSError as exc:
            self.log('Could not save replay factors: ' + str(exc))
        finally:
            if temporary.exists():
                temporary.unlink()

    def enrich(self, event, live_cache, now):
        if not isinstance(event, dict) or not event.get('replaydata'):
            return event
        if event.get('newReplay') is not True and (not self.records or event.get('mutators')):
            return event
        identity = self.identity(event)
        if identity is None:
            return event
        names = (event.get('main'), event.get('ally'))
        observed = getattr(live_cache, 'player_names', ())
        paired = (event.get('newReplay') is True and len(observed) == 2
                  and all(isinstance(n, str) and n for n in names)
                  and sorted(names) == sorted(observed))
        # Consume a matched session even if the native parser already knows the
        # factors, or this was ordinary Brutal rather than a Brutal+ game.
        if paired:
            try:
                ended = self.end_time(event['file'])
                first_seen, last_seen = live_cache.session_first_seen_wall, live_cache.last_seen_wall
                paired = (first_seen is not None and last_seen is not None
                          and math.isfinite(ended) and ended >= first_seen - 2
                          and abs(ended - last_seen) <= 120
                          and self.identity(event) == identity)
            except Exception as exc:
                self.log('Replay time could not be verified: ' + str(exc))
                paired = False
        enriched = live_cache.enrich_event(event, now) if paired else event
        try:
            brutal_plus = float(event.get('B+', 0))
        except (TypeError, ValueError):
            return event
        if not math.isfinite(brutal_plus) or brutal_plus <= 0:
            return event
        if event.get('mutators'):
            return event
        # A historical view may read its own stored factors, never live factors.
        if identity in self.records:
            return dict(event, mutators=list(self.records[identity]))
        if not paired:
            return event
        factors = enriched.get('mutators', [])
        if factors and all(isinstance(f, str) and f in self.allowed for f in factors):
            self.save(identity, list(dict.fromkeys(factors)))
            return enriched
        return event
