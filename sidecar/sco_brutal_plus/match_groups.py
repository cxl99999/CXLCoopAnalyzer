"""Match different SC2 client recordings using corroborating evidence from the replay bytes."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
from importlib import import_module
from io import BytesIO
import json
import logging
import os
import re
import struct
from pathlib import Path
import threading
import uuid

from .replay_files import file_stamp, online_file


@dataclass(frozen=True)
class Match:
    key: str
    record: object
    media: tuple
    hashes: tuple


@lru_cache(maxsize=1)
def installed_builds():
    from s2protocol import versions
    return sorted(int(name[8:-3]) for name in versions.list_all()
                  if name.startswith('protocol') and name.endswith('.py') and name[8:-3].isdigit())


def protocol(build):
    # The vendor's legacy imp loader can return another thread's half-loaded
    # short-name module. Normal package imports use Python's per-module lock.
    return import_module('s2protocol.versions.protocol' + str(build).zfill(5))


def game_version(header):
    version = header.get('m_version') or {}
    parts = [version.get(key) for key in ('m_major', 'm_minor', 'm_revision', 'm_build')]
    if any(type(part) is not int for part in parts):
        return ''
    text = '.'.join(map(str, parts))
    data = header.get('m_dataBuildNum')
    if type(data) is int and data != version.get('m_baseBuild'):
        text += f' (data {data})'
    return text


def saved_game_version(proof):
    value = (proof or {}).get('game_version')
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,10}){3}(?: \(data [0-9]{1,10}\))?', value):
        return value
    return ''


@lru_cache(maxsize=8)
def fixed_drive(root):
    if os.name == 'nt' and len(root) == 3 and root[1] == ':':
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(root) == 3  # DRIVE_FIXED
    return False


@lru_cache(maxsize=1)
def header_decoder():
    return protocol(installed_builds()[-1]).decode_replay_header


def version_from_file(path, digest, stamp, verified=False):
    """Read the user-data prefix. A verified manifest stamp already binds it to the replay."""
    import mpyq
    info = os.stat(path)
    if not online_file(info) or file_stamp(info) != stamp:
        return ''
    with open(path, 'rb') as stream:
        if not verified:
            if hashlib.file_digest(stream, 'md5').hexdigest() != digest:
                return ''
            stream.seek(0)
        prefix = mpyq.MPQUserDataHeader._make(struct.unpack(mpyq.MPQUserDataHeader.struct_format, stream.read(16)))
        size = prefix.user_data_header_size
        if prefix.magic != b'MPQ\x1b' or not 0 < size <= 65536 or size > prefix.mpq_header_offset - 16:
            return ''
        header = header_decoder()(stream.read(size))
    return game_version(header) if file_stamp(os.stat(path)) == stamp else ''


def identify(contents, protocol_build=None):
    """Return a strong, client-independent lobby and command-stream identity."""
    import mpyq
    archive = mpyq.MPQArchive(BytesIO(contents))
    builds = installed_builds()
    header = header_decoder()(archive.header['user_data_header']['content'])
    base = header['m_version']['m_baseBuild']
    build = int(protocol_build) if protocol_build is not None else max(b for b in builds if b <= base)
    decoder = protocol(build)
    details = decoder.decode_replay_details(archive.read_file('replay.details'))
    players = []
    for player in details['m_playerList']:
        toon = player.get('m_toon') or {}
        if toon.get('m_id', 0) > 0:
            players.append((toon['m_region'], toon['m_realm'], toon['m_id']))
    if len(players) != 2 or len(set(players)) != 2:
        return None
    raw = archive.read_file('replay.initData')
    lobby = decoder.decode_replay_initdata(raw)['m_syncLobbyState']
    desc = lobby['m_gameDescription']
    seed = desc['m_randomValue']
    if not seed or seed != lobby['m_lobbyState']['m_randomSeed']:
        return None
    # Recordings can end at different loops. Compare an identical prefix of real
    # commands in addition to the full binary lobby; short matches stand alone.
    commands = archive.read_file('replay.game.events') or b''
    if len(commands) < 2048 or not details.get('m_timeUTC') or not desc.get('m_mapFileSyncChecksum'):
        return None
    fields = dict(build=header['m_version']['m_baseBuild'], map_crc=desc['m_mapFileSyncChecksum'],
                  mod_crc=desc.get('m_modFileSyncChecksum'), seed=seed, players=sorted(players),
                  lobby_sha256=hashlib.sha256(raw).hexdigest(),
                  commands_sha256=hashlib.sha256(commands[:2048]).hexdigest())
    proof = hashlib.sha256(json.dumps(fields, sort_keys=True).encode('ascii')).hexdigest()
    loops = header['m_elapsedGameLoops']
    return dict(key=proof, **fields, end_filetime=details['m_timeUTC'], loops=loops,
                game_version=game_version(header))


def read_verified(path, expected_md5, build):
    info = os.stat(path)
    if not online_file(info):
        raise OSError('Replay is unavailable')
    contents = Path(path).read_bytes()
    if file_stamp(os.stat(path)) != file_stamp(info) or hashlib.md5(contents).hexdigest() != expected_md5:
        raise OSError('Replay contents changed')
    # Only an explicit "insufficient evidence" result is cacheable. A transient
    # decoder/import error must remain eligible for a later verification.
    return identify(contents, build)


def start_seconds(proof):
    # Faster game speed is about 22.4 loops per real second. This check only
    # vetoes a candidate already equal on seed, whole lobby, players and commands.
    return proof['end_filetime'] / 10_000_000 - proof['loops'] / 22.4


def valid(proof):
    if not isinstance(proof, dict):
        return False
    try:
        fields = {k:proof[k] for k in ('build', 'map_crc', 'mod_crc', 'seed', 'players',
                                      'lobby_sha256', 'commands_sha256')}
        return (type(proof['end_filetime']) is int and type(proof['loops']) is int and
                hashlib.sha256(json.dumps(fields, sort_keys=True).encode('ascii')).hexdigest() == proof['key'])
    except (KeyError, TypeError, ValueError):
        return False


class Evidence:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.version = 0
        self.records = {}
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data.get('version') == 1:
                for digest, item in data['records'].items():
                    if isinstance(digest, str) and len(digest) == 32 and (item is None or valid(item)):
                        self.records[digest] = item
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            pass

    def add(self, updates):
        if not updates:
            return
        with self.lock:
            self.records = dict(self.records, **updates)
            self.version += 1
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix('.tmp-' + uuid.uuid4().hex)
                tmp.write_text(json.dumps({'version':1, 'records':self.records},
                               separators=(',', ':')), encoding='utf-8')
                os.replace(tmp, self.path)
            except OSError as exc:
                logging.getLogger(__name__).warning('Could not save replay identity cache: %s', exc)


@lru_cache(maxsize=8)
def cache(path):
    return Evidence(Path(path))
