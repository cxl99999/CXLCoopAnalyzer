"""Match Blizzard's local cooperative game summaries to replay identities."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import time
import zlib


FILETIME_EPOCH = 116444736000000000
MAX_SUMMARY = 8 * 1024 * 1024
TRY_TAGS = (b'TRY1', b'TRY2', b'TRY3', b'TRY4')


class _Reader:
    """Read the tagged structures in an inflated S2GS container."""
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, count):
        if count < 0 or self.pos + count > len(self.data):
            raise ValueError('Invalid summary span')
        start = self.pos
        self.pos += count
        return self.data[start:self.pos]

    def vint(self):
        first = self.data[self.pos]
        self.pos += 1
        byte = first
        value = (first >> 1) & 63
        shift = 6
        while byte & 128:
            if shift > 69:
                raise ValueError('Invalid summary integer')
            byte = self.data[self.pos]
            self.pos += 1
            value |= (byte & 127) << shift
            shift += 7
        return -value if first & 1 else value

    def size(self):
        count = self.vint()
        if count < 0 or count > len(self.data) - self.pos:
            raise ValueError('Invalid summary count')
        return count

    def value(self, depth=0):
        if depth > 64:
            raise ValueError('Invalid summary nesting')
        kind = self.data[self.pos]
        self.pos += 1
        if kind == 0:
            return [self.value(depth + 1) for _ in range(self.size())]
        if kind == 1:
            bits = self.vint()
            if bits < 0:
                raise ValueError('Invalid bit count')
            return self.take((bits + 7) // 8)
        if kind == 2:
            return self.take(self.size())
        if kind == 3:
            self.vint()
            return self.value(depth + 1)
        if kind == 4:
            return self.value(depth + 1) if self.take(1) != b'\0' else None
        if kind == 5:
            return {self.vint(): self.value(depth + 1) for _ in range(self.size())}
        if kind == 6:
            return self.take(1)[0]
        if kind == 7:
            return self.take(4)
        if kind == 8:
            return int.from_bytes(self.take(8), 'big')
        if kind == 9:
            return self.vint()
        raise ValueError('Unknown summary value tag')


def parse_summary(path, identity_only=False):
    """Read a content-addressed S2GS file. Returns None without two human slots."""
    path = Path(path)
    if path.stat().st_size > MAX_SUMMARY:
        raise ValueError('Oversized summary')
    packed = path.read_bytes()
    if len(packed) < 17 or packed[:4] != b'ZpmC':
        raise ValueError('Invalid S2GS header')
    digest = hashlib.sha256(packed).hexdigest()
    if digest != path.stem.lower():
        raise ValueError('Summary depot hash mismatch')
    size = int.from_bytes(packed[8:16], 'little')
    if not 0 < size <= MAX_SUMMARY:
        raise ValueError('Invalid uncompressed size')
    inflater = zlib.decompressobj()
    data = inflater.decompress(packed[16:], size + 1)
    if len(data) != size or not inflater.eof or inflater.unused_data:
        raise ValueError('Invalid compressed summary')
    reader = _Reader(data)
    if identity_only:
        # The roster (tag 3) and 32-bit game seed (tag 4) precede the large
        # property, translation and score tables in Blizzard's S2GS header.
        # Verify the compressed blob above; defer unneeded object decoding.
        if reader.take(1) != b'\x05':
            raise ValueError('Invalid summary identity header')
        header = {}
        for _ in range(reader.size()):
            tag = reader.vint()
            header[tag] = reader.value()
            if 3 in header and 4 in header:
                break
    else:
        header = reader.value()
    humans = {}
    for index, slot in enumerate(header[3]):
        toon = slot[0][1]
        if isinstance(toon, dict):
            region, program, realm, player = (toon[0][i] for i in range(4))
            if program.lstrip(b'\0') != b'S2':
                continue
            humans[index] = (region, realm, player)
    if len(humans) != 2 or len(set(humans.values())) != 2:
        return None
    raw_seed = header.get(4)
    if not isinstance(raw_seed, bytes) or len(raw_seed) != 4:
        return None
    identity = {'players': tuple(sorted(humans.values())),
                'seed': int.from_bytes(raw_seed, 'big'), 'digest': digest}
    if identity_only:
        return identity
    identity.update(end=header[8], duration=header[7])
    tags = {}
    for row in reader.value()[0]:
        tag = row.get(9)
        if tag in TRY_TAGS:
            key = tuple(row[1][k] for k in (0, 1))
            if key in tags or tag in tags.values():
                raise ValueError('Ambiguous score definitions')
            tags[key] = tag
    if len(tags) != 4:
        return None
    reader.value()  # roster; the header already contains the same human toons
    scores = {}
    while reader.pos < len(data):
        for row in reader.value()[0]:
            tag = tags.get(tuple(row[0][k] for k in (0, 1)))
            if tag is None:
                continue
            slot_scores = [row[1][idx] for idx in humans]
            if (tag in scores or any(len(values) != 1 for values in slot_scores)
                    or any(type(values[0].get(0)) is not int for values in slot_scores)):
                return None
            values = [values[0][0] for values in slot_scores]
            if values[0] != values[1]:
                return None
            scores[tag] = values[0]
    if set(scores) != set(TRY_TAGS):
        return None
    ordered = tuple(scores[tag] for tag in TRY_TAGS)
    nonzero = tuple(v for v in ordered if v)
    if (len(set(nonzero)) != len(nonzero) or any(v < 2 or v > 69 for v in nonzero)
            or ordered != nonzero + (0,) * (4 - len(nonzero))):
        return None
    return dict(identity, indexes=nonzero)


def replay_identity(header, details, init):
    lobby = init['m_syncLobbyState']
    seed = lobby['m_gameDescription'].get('m_randomValue')
    if type(seed) is not int or seed != lobby['m_lobbyState'].get('m_randomSeed'):
        return None
    players = []
    for player in details['m_playerList']:
        toon = player.get('m_toon') or {}
        number = toon.get('m_id')
        if type(number) is int and number > 0:
            players.append((toon['m_region'], toon['m_realm'], number))
    if len(players) != 2 or len(set(players)) != 2:
        return None
    return {'players': tuple(sorted(players)), 'seed': seed,
            'end': (details['m_timeUTC'] - FILETIME_EPOCH) / 10000000,
            'duration': header['m_elapsedGameLoops'] / 16}


def default_roots():
    root = os.environ.get('PROGRAMDATA')
    if not root:
        return []
    return [Path(root) / name / 'Battle.net' / 'Cache' for name in
            ('Blizzard Entertainment', 'Blizzard Entertainment - Copy')]


class SummaryIndex:
    """Worker-only. Index headers once; decode score tables lazily for matches."""
    def __init__(self, roots=None, should_stop=None):
        self.roots = tuple(default_roots() if roots is None else map(Path, roots))
        self.should_stop = should_stop or (lambda: False)
        self.files = {}
        self.file_digests = set()
        self.by_players = defaultdict(list)
        self.scores = {}
        self.last_scan = None
        self.revision = 0

    def refresh(self, min_interval=60):
        now = time.monotonic()
        if self.last_scan is not None and now - self.last_scan < min_interval:
            return self.revision
        files = {}
        for root in self.roots:
            if not root.is_dir():
                continue
            for folder, _, names in os.walk(root):
                if self.should_stop():
                    return self.revision
                for name in names:
                    if not name.lower().endswith('.s2gs'):
                        continue
                    if self.should_stop():
                        return self.revision
                    path = Path(folder) / name
                    try:
                        stat = path.stat()
                        stamp = stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                        previous = self.files.get(path)
                        if previous and previous[0] == stamp:
                            files[path] = previous
                            continue
                        try:
                            entry = parse_summary(path, identity_only=True)
                            if entry:
                                entry['path'] = path
                        except (ValueError, KeyError, TypeError, AttributeError,
                                IndexError, OverflowError, zlib.error):
                            entry = None
                        files[path] = stamp, entry
                    except OSError:
                        continue
        rows = defaultdict(dict)
        for _, entry in files.values():
            if entry:
                rows[entry['players']][entry['digest']] = entry
        # Publish one complete scan. Cancellation keeps the previous scores,
        # file identities, revision and last-scan time intact.
        if self.should_stop():
            return self.revision
        self.by_players = {players: list(entries.values()) for players, entries in rows.items()}
        if files != self.files:
            self.revision += 1
            self.file_digests = {path.stem.lower() for path in files}
            available = {entry['digest'] for _, entry in files.values() if entry}
            self.scores = {key: result for key, result in self.scores.items() if key in available}
        self.files = files
        self.last_scan = now
        return self.revision

    def lookup(self, header, details, init):
        """Return a verified pair of identical, nonzero TRY score lists, or None."""
        try:
            identity = replay_identity(header, details, init)
        except (TypeError, KeyError, ValueError):
            return None
        return self.lookup_identity(identity)

    def proof_files_absent(self, identity, digest):
        """An expired cache may reuse a previously verified content-bound score.

        A present but corrupt file or an ambiguous pair/seed must be rechecked.
        """
        players = tuple(sorted(tuple(p) for p in identity['players']))
        return (digest not in self.file_digests and not any(
            row['seed'] == identity['seed'] for row in self.by_players.get(players, ())))

    def lookup_identity(self, identity):
        """Accept replay_identity() output including data reloaded from JSON."""
        if not isinstance(identity, dict):
            return None
        try:
            players = tuple(sorted(tuple(player) for player in identity['players']))
            if (len(players) != 2 or players[0] == players[1]
                    or any(len(p) != 3 or any(type(n) is not int or n <= 0 for n in p) for p in players)
                    or type(identity['seed']) is not int
                    or type(identity['end']) not in (int, float)
                    or type(identity['duration']) not in (int, float)):
                return None
        except (KeyError, TypeError):
            return None
        candidates = [row for row in self.by_players.get(players, ()) if row['seed'] == identity['seed']]
        if len(candidates) != 1:
            return None
        row = candidates[0]
        digest = row['digest']
        if digest not in self.scores:
            try:
                full = parse_summary(row['path'])
            except (OSError, ValueError, KeyError, TypeError, AttributeError,
                    IndexError, OverflowError, zlib.error):
                return None
            self.scores[digest] = full
        full = self.scores[digest]
        if (not full or not full['indexes']
                or not abs(full['end'] - identity['end']) <= 120
                or not abs(full['duration'] - identity['duration']) <= 180):
            return None
        return {'indexes': list(full['indexes']), 'summary_sha256': digest,
                'seed': row['seed'], 'end_difference_seconds': round(full['end'] - identity['end'], 3),
                'duration_difference_seconds': round(full['duration'] - identity['duration'], 3)}

