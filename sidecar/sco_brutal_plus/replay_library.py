"""Read-only replay sources for Games. Statistics still uses SCO's current-file projection."""
from pathlib import Path
from types import SimpleNamespace
from collections import defaultdict
import ctypes
import hashlib
import json
import logging
import os
from .data_paths import state_root

from .database import cooperative, normalized
from .replay_files import file_status, is_replay
from . import match_groups


EMPTY = {}


def library_metadata(root):
    file = Path(root) / 'data' / 'library.json'
    try:
        return json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def account_folder(root, selected=None):
    """Resolve the configured Accounts folder. Never create directories on the source drive."""
    if selected and Path(selected).is_dir():
        return Path(selected)
    configured = library_metadata(root).get('account_folder')
    if configured and Path(configured).is_dir():
        return Path(configured)
    docs = ctypes.create_unicode_buffer(260)
    if os.name == 'nt' and not ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, docs):
        return Path(docs.value) / 'StarCraft II' / 'Accounts'
    return Path.home() / 'Documents' / 'StarCraft II' / 'Accounts'


def verified_copy_stamp(analysis):
    account = normalized(analysis._current_database.root)
    cached = getattr(analysis, '_replay_verified_copies', None)
    root = state_root()
    metadata = library_metadata(root)
    entries = []
    if normalized(metadata.get('account_folder') or '') == account:
        for digest, path in metadata.get('verified_copies', {}).items():
            if not is_replay(path) or file_status(path) != 'local':
                continue
            try:
                info = os.stat(path)
                entries.append((digest, path, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
            except OSError:
                pass
    stamp = (account, tuple(sorted(entries)))
    if cached is not None and cached[0] == stamp:
        return stamp
    copies = {}
    for digest, path, size, mtime, ctime in entries:
        try:
            with open(path, 'rb') as f:
                actual = hashlib.file_digest(f, 'md5').hexdigest()
            after = os.stat(path)
            if actual == digest and (after.st_size, after.st_mtime_ns, after.st_ctime_ns) == (size, mtime, ctime):
                copies[digest] = path
        except OSError:
            pass
    analysis._replay_verified_copies = stamp, copies
    return stamp


def _verified_copies(analysis):
    cached = getattr(analysis, '_replay_verified_copies', None)
    if cached is None or cached[0][0] != normalized(analysis._current_database.root):
        verified_copy_stamp(analysis)
    copies = analysis._replay_verified_copies[1]
    return copies


def is_verified_copy(analysis, record):
    return bool(analysis and record and getattr(analysis, '_current_database', None)
                and _verified_copies(analysis).get(record.hash) == record.file)


def is_archived(analysis, record):
    """Whether the record is available only as saved data; physical actions also verify its bytes."""
    if not analysis or not record or not getattr(analysis, '_current_database', None):
        return False
    group = getattr(analysis, '_match_by_hash', {}).get(record.hash)
    if group is not None:
        return not group.media
    return record.hash not in analysis.parsed_replays and not is_verified_copy(analysis, record)


def evidence(analysis):
    path = Path(getattr(analysis, 'cachefile', state_root() / 'cache_overall_stats'))
    return match_groups.cache(path.parent / 'data' / 'replay_matches.json')


def refresh_match_headers(analysis):
    """Compute missing content identities in the existing database worker only."""
    store = analysis._current_database
    cache = evidence(analysis)
    with store.records_lock:
        records = {r.hash:r for r in store.records.values() if r.hash and cooperative(r)}
    records.update((r.hash, r) for r in list(analysis.ReplayDataAll) if r.hash and cooperative(r))
    paths = {digest:path for path, digest in store.files.values() if digest in records}
    verified_copy_stamp(analysis)
    paths.update(_verified_copies(analysis))
    updates = {}
    store.retry_match_headers = False
    for digest, path in paths.items():
        if store.stopping.is_set():
            return
        if digest in cache.records or digest not in records:
            continue
        if not read_identity(updates, records[digest], path):
            store.retry_match_headers = True
    cache.add(updates)
    return bool(updates)


def read_identity(updates, record, path):
    build = getattr(record, 'build', None) or {}
    try:
        updates[record.hash] = match_groups.read_verified(path, record.hash, build.get('protocol_build'))
        return True
    except OSError:
        pass  # An inaccessible file or a path changing during the read can be retried.
    except Exception:
        logging.getLogger(__name__).exception('Cannot verify match identity for replay %s', record.hash)
    return False


def identify_new_record(analysis, record):
    """The parser has accepted these bytes. Resolve their identity before publishing the row."""
    if not record.hash:
        return
    cache = evidence(analysis)
    if record.hash not in cache.records:
        updates = {}
        if not read_identity(updates, record, record.file):
            analysis._current_database.retry_match_headers = True
        cache.add(updates)


def record_quality(r):
    stats = getattr(r, 'player_stats', None)
    players = r.players[1:3]
    points = sum(len(series or ()) for player in stats.values() if isinstance(player, dict)
                 for field, series in player.items() if field in ('killed', 'army', 'mining', 'supply')
                 and isinstance(series, (list, tuple, dict))) if isinstance(stats, dict) else 0
    return (bool(r.full_analysis), sum(p.get('kills') is not None for p in players),
            sum(len(p.get('units') or {}) for p in players), len(getattr(r, 'amon_units', None) or {}),
            points, r.version or 0, getattr(r, 'length', None) or 0)


def match_info(analysis, record):
    group = getattr(analysis, '_match_by_hash', {}).get(record.hash)
    if group is not None:
        return group
    known = record.hash in getattr(analysis, 'parsed_replays', ())
    return match_groups.Match('md5:' + record.hash, record, (record,) if known else (), (record.hash,))


def groups(analysis):
    store = getattr(analysis, '_current_database', None)
    current = analysis.ReplayData
    cache = evidence(analysis)
    copies = _verified_copies(analysis) if store is not None else EMPTY
    files = getattr(store, 'files', EMPTY)
    checked = getattr(store, 'loaded', False)
    stamp = (id(current), len(current or ()), getattr(store, 'revision', None), getattr(store, 'root', None),
             id(files), id(copies), checked, cache.version)
    if getattr(analysis, '_match_stamp', None) == stamp:
        return analysis._match_rows
    by_hash, physical = {}, defaultdict(dict)
    history = []
    if store:
        with store.records_lock:
            history = list(store.records.values())
        prefix = normalized(store.root).rstrip(os.sep) + os.sep
        history = [r for r in history if cooperative(r) and normalized(r.file).startswith(prefix)]
    for r in (current or ()):
        key = normalized(r.file)
        if not checked and (key not in files or files[key][1] == r.hash):
            physical[r.hash][key] = r.file
    for path, digest in files.values():
        physical[digest][normalized(path)] = path
    for digest, path in copies.items():
        physical[digest][normalized(path)] = path
    for r in [*(current or ()), *history]:
        previous = by_hash.get(r.hash)
        if r.hash and (previous is None or (r is not previous and record_quality(r) > record_quality(previous))):
            by_hash[r.hash] = r

    proofs = cache.records
    partitions = defaultdict(list)
    for digest in by_hash:
        proof = proofs.get(digest)
        key = 'match:' + proof['key'] if proof else 'md5:' + digest
        partitions[key].append(digest)
    by_member, rows = {}, []
    def assemble(key, digests):
        media = []
        for digest in digests:
            r = by_hash[digest]
            paths = physical[digest]
            for file in sorted(paths.values(), key=lambda p:(normalized(p) != normalized(r.file), normalized(p))):
                media.append(r if r.file == file else r._replace(file=file))
        ranked = sorted(digests, key=lambda d:(record_quality(by_hash[d]), bool(physical[d]), d), reverse=True)
        order = {d:i for i,d in enumerate(ranked)}
        media.sort(key=lambda r:order[r.hash])
        record = by_hash[ranked[0]]
        if media and media[0].hash == record.hash:
            record = media[0]
        group = match_groups.Match(key, record, tuple(media), tuple(sorted(digests)))
        rows.append(record)
        for digest in digests:
            by_member[digest] = group
    for key, digests in partitions.items():
        if len(digests) > 1:
            starts = [match_groups.start_seconds(proofs[d]) for d in digests]
            if max(starts) - min(starts) > 120:
                for digest in digests:
                    assemble('md5:' + digest, [digest])
                continue
        assemble(key, digests)
    analysis._match_by_hash = by_member
    analysis._match_members = list(by_hash.values())
    analysis._match_rows = sorted(rows, key=lambda r:(r.date, r.hash), reverse=True)
    analysis._match_sources = current, files, copies
    analysis._match_stamp = stamp
    return analysis._match_rows


def games_rows(analysis, terms=()):
    if analysis is None:
        return []
    rows = groups(analysis)
    if terms:
        matched = type(analysis).search(SimpleNamespace(ReplayData=analysis._match_members), *terms)
        keys = {analysis._match_by_hash[r.hash].key for r in matched}
        return [r for r in rows if analysis._match_by_hash[r.hash].key in keys]
    return rows


def cached_event(analysis, record):
    """Use the original cache formatter with only the chosen hash-authorized record in view."""
    if not analysis or not record or not record.full_analysis:
        return None
    view = SimpleNamespace(ReplayDataAll=(record,), main_handles=analysis.main_handles)
    event = type(analysis).get_data_for_overlay(view, record.hash)
    group = getattr(analysis, '_match_by_hash', {}).get(record.hash)
    own_file = next((r.file for r in group.media if r.hash == record.hash), None) if group else None
    if event is not None and own_file:
        event['file'] = own_file
    elif event is not None and (group is not None or is_archived(analysis, record)):
        # No physical path from an archived record can be used as supporting factor evidence.
        event['file'] = 'archive:' + record.hash
        event['scoArchivedReplay'] = True
    return event


def ordered_ids(record, handles):
    """Use the same account perspective as SCO's full event and cache readers."""
    if record.players[2].get('handle') in handles and record.players[1].get('handle') not in handles:
        return 2, 1
    return 1, 2


def summary_event(analysis, record):
    """Format saved quick-index fields for records that have no matching replay media."""
    if not record or record.full_analysis or not is_archived(analysis, record):
        return None
    slots = ordered_ids(record, analysis.main_handles)
    difficulties = [record.difficulty[i - 1] for i in slots]
    event = {
        'replaydata': True, 'file': 'archive:' + record.hash, 'hash': record.hash,
        'scoArchivedReplay': True, 'scoArchiveSummary': True, 'map_name': record.map_name,
        'weekly': record.weekly, 'extension': record.extension, 'B+': record.brutal_plus,
        'difficulty': ('/'.join(difficulties) if difficulties[0] != difficulties[1] else difficulties[0]),
        'mutators': record.mutators, 'result': record.result, 'date': record.date,
        # The original renderer multiplies wall seconds by 1.4 for the game clock.
        'length': record.accurate_length / 1.4 if record.accurate_length is not None else None,
    }
    for side, slot in zip(('main', 'ally'), slots):
        player = record.players[slot]
        for suffix, field in (('', 'name'), ('Commander', 'commander'), ('CommanderLevel', 'commander_level'),
                              ('APM', 'apm'), ('Prestige', 'prestige_name'), ('Masteries', 'masteries')):
            if player.get(field) is not None:
                event[side + suffix] = player[field]
    return event
