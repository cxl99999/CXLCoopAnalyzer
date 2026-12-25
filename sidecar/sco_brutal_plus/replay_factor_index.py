"""Content-bound replay evidence and stat-only lookups for the replay browser."""
from pathlib import Path
import hashlib
import json
import os
import threading
import time
import uuid
from concurrent.futures import CancelledError
from functools import lru_cache


if os.name == 'nt':
    import ctypes
    from ctypes import wintypes

    class FileBasicInfo(ctypes.Structure):
        _fields_ = [('creation', ctypes.c_int64), ('access', ctypes.c_int64),
                    ('write', ctypes.c_int64), ('change', ctypes.c_int64),
                    ('attributes', wintypes.DWORD)]

    class ByHandleFileInfo(ctypes.Structure):
        _fields_ = [('attributes', wintypes.DWORD), ('created', wintypes.FILETIME),
                    ('accessed', wintypes.FILETIME), ('written', wintypes.FILETIME),
                    ('volume', wintypes.DWORD), ('size_high', wintypes.DWORD),
                    ('size_low', wintypes.DWORD), ('links', wintypes.DWORD),
                    ('index_high', wintypes.DWORD), ('index_low', wintypes.DWORD)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    get_identity = kernel.GetFileInformationByHandle
    get_identity.argtypes = [wintypes.HANDLE, ctypes.POINTER(ByHandleFileInfo)]
    get_identity.restype = wintypes.BOOL
    open_attributes = kernel.CreateFileW
    open_attributes.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    open_attributes.restype = wintypes.HANDLE
    get_info = kernel.GetFileInformationByHandleEx
    get_info.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    get_info.restype = wintypes.BOOL
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL


def signature(path):
    if os.name != 'nt':
        info = path.stat()
        return (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino, info.st_ctime_ns)

    # Read all attributes from one open file. A replacement cannot mix one
    # file's ID with another's ChangeTime, and Qt selections need only one open.
    handle = open_attributes(str(path), 0x80, 7, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        identity, basic = ByHandleFileInfo(), FileBasicInfo()
        if not get_identity(handle, ctypes.byref(identity)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not get_info(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic)):
            raise ctypes.WinError(ctypes.get_last_error())
        # FILETIME uses 100 ns ticks since 1601; keep mtime/ctime in stat's
        # Unix nanoseconds, plus the original Windows-specific ChangeTime.
        epoch = 116444736000000000
        return (identity.size_high << 32 | identity.size_low, (basic.write - epoch) * 100,
                (basic.creation - epoch) * 100, identity.volume,
                identity.index_high << 32 | identity.index_low, basic.change)
    finally:
        close_handle(handle)


def hex_digest(value, length):
    return (isinstance(value, str) and len(value) == length
            and all(c in '0123456789abcdef' for c in value))


def hash_replay(path):
    sha, md5 = hashlib.sha256(), hashlib.md5()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(chunk)
            md5.update(chunk)
    return md5.hexdigest(), sha.hexdigest()


@lru_cache(maxsize=1)
def pool_rules():
    return json.loads(Path(__file__).with_name('brutal_pool.json').read_text(encoding='utf-8'))


def migration_exclusion(result, build):
    """Skip decoding only when replay-bound facts exclude the new first-game gate."""
    if result['source'] == 'retry_indexes':
        return 'retry_indexes'
    base = build.get('replay_build') if isinstance(build, dict) else None
    if type(base) is int and base < 92028:
        return 'unsupported_rng_build'
    status = result.get('seed_status')
    if status in ('not_brutal_plus', 'unsupported_player_layout', 'nonzero_retry_indexes',
                  'invalid_retry_indexes', 'unsupported_brutal_plus', 'unsupported_development_startup'):
        return status
    proof = result.get('pool_proof') or {}
    if proof.get('starcoop_sha256') and proof.get('map_sha256'):
        from .seed_factors import audit_tables
        audit = audit_tables()
        if proof['starcoop_sha256'] not in audit['starcoop']:
            return 'unverified_starcoop'
        if not audit['maps'].get(proof['map_sha256'], {}).get('approved'):
            return 'unaudited_map'
    return None


# Results of the content allowlist (seed_audit.json), not of the replay itself.
CONTENT_REJECTIONS = frozenset(('unverified_starcoop', 'unaudited_map', 'unaudited_later_dependency',
                                'missing_map_dependency'))


def content_revision():
    from .seed_factors import audit_tables
    return audit_tables()['revision']


def resolved_observations(result, allowed):
    """Combine observations bound to this replay's SHA and its exact map/mod set."""
    icons = result.get('verified_icons')
    names = list(result['mutators'])
    evidence = list(result['evidence'])
    source = result['source']
    complete = False
    if (isinstance(icons, dict) and isinstance(icons.get('mutators'), list)
            and icons['mutators'] and all(n in allowed for n in icons['mutators'])
            and icons.get('screenshot_sha256') and all(isinstance(h, str) and len(h) == 64
            and all(c in '0123456789abcdef' for c in h) for h in icons['screenshot_sha256'])):
        complete = icons.get('complete') is True and set(names) <= set(icons['mutators'])
        names = list(dict.fromkeys(icons['mutators'] + names))
        evidence.append(dict(type='verified_screenshot', **icons))
        source = 'screenshot'
    proof = result.get('pool_proof')
    if proof and names and not complete:
        rules = pool_rules()
        limits = rules['levels'].get(str(proof['level']))
        if limits and all(n in rules['points'] for n in names):
            total = sum(rules['points'][n] for n in names)
            # Every remaining random-pool factor costs at least one point.
            if (limits['MutatorsMin'] <= len(names) <= limits['MutatorsMax']
                    and limits['PointsMin'] <= total <= limits['PointsMax']
                    and (len(names) == limits['MutatorsMax'] or total == limits['PointsMax'])):
                complete = True
                source = 'pool_limit'
                evidence.append(dict(type='pool_limit', points=total, **limits, **proof))
    if not names and source == 'tracker_error':
        return None
    return dict(result, source=source, complete=complete, mutators=names, evidence=evidence)


def effective_evidence(result, allowed):
    if result['source'] == 'seed_reconstruction' or result['complete']:
        return result
    observed = resolved_observations(result, allowed)
    if observed is None and result.get('previous_summary_mutators'):
        return result
    return observed


def from_verified_summary(result, observed, match, allowed):
    """A persisted TRY proof must still agree with this replay and its observations."""
    if (not isinstance(match, dict) or not hex_digest(match.get('summary_sha256'), 64)
            or type(match.get('seed')) is not int
            or match['seed'] != result.get('summary_identity', {}).get('seed')):
        return None
    from .replay_factors import RETRY_NAMES
    indexes = match.get('indexes')
    if (not isinstance(indexes, list) or not 1 <= len(indexes) <= 4
            or not all(type(i) is int and 1 < i <= len(RETRY_NAMES) for i in indexes)
            or len(set(indexes)) != len(indexes)):
        return None
    names = [RETRY_NAMES[i - 1] for i in indexes]
    if not set((observed or result)['mutators']) <= set(names) <= allowed:
        return None
    return dict(result, verified_summary=match, mutators=names, complete=True, source='score_summary',
                evidence=[*(observed or result)['evidence'], dict(type='score_summary', **match)])


class ReplayFactorIndex:
    def __init__(self, path, allowed, reader=None, log=None, summary_index=None):
        self.path, self.allowed = Path(path), set(allowed) - {'Random'}
        from .replay_factors import READER_VERSION
        self.reader_version = READER_VERSION
        self.reader, self.log = reader, log or (lambda message: None)
        if summary_index is None and reader is None:
            from .summary_factors import SummaryIndex
            summary_index = SummaryIndex()
        self.summaries = summary_index
        self.resolved = {}
        self.lock = threading.RLock()
        self.save_lock = threading.Lock()
        # 'paths' is also the search index. Only advertise bindings verified by
        # stat in this process. 'bindings' additionally retains offline paths.
        self.records, self.bindings, self.paths = {}, {}, {}
        self.hash_reads = self.decode_calls = self.binding_hits = 0
        self.dirty, self.writable = False, True
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding='utf-8'))
                if data.get('version') != 1 or not isinstance(data.get('records'), dict):
                    raise ValueError('Unsupported replay factor evidence cache')
                for sha, item in data['records'].items():
                    if isinstance(item, dict):
                        item.setdefault('reader_version', data.get('reader_version', 0))
                    if (len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha)
                            or not self.valid(item)):
                        raise ValueError('Invalid replay factor evidence entry')
                    # The allowlist has grown since this game was turned away: read it again.
                    if (item.get('seed_status') in CONTENT_REJECTIONS
                            and item.get('content_revision') != content_revision()):
                        item['reader_version'] = 0
                self.records = data['records']
                if data.get('binding_version') == 1 and isinstance(data.get('paths'), dict):
                    self.restore_bindings(data['paths'])
            except OSError as exc:
                self.writable = False
                self.log('Replay evidence cache left unchanged: ' + str(exc))
            except Exception as exc:
                # Damaged contents. Everything in it can be read again from the replays.
                self.records, self.bindings = {}, {}
                aside = self.path.with_name(f'{self.path.name}.corrupt_{time.time_ns()}')
                try:
                    os.replace(self.path, aside)
                    self.log(f'Replay evidence cache is damaged ({exc}), kept as {aside.name}')
                except OSError:
                    self.writable = False
                    self.log('Replay evidence cache left unchanged: ' + str(exc))

    def restore_bindings(self, bindings):
        for key, row in bindings.items():
            if ('\0' in key or not os.path.isabs(key) or key != os.path.normcase(os.path.abspath(key))
                    or not isinstance(row, list) or len(row) != 3):
                continue
            stamp, md5, sha = row
            if (not isinstance(stamp, list) or len(stamp) != 6
                    or not all(type(n) is int for n in stamp)
                    or not hex_digest(md5, 32) or not hex_digest(sha, 64)):
                continue
            raw = self.records.get(sha)
            if not raw or raw.get('replay_md5') != md5:
                continue
            self.bindings[key] = (tuple(stamp), md5, sha)
            if raw.get('reader_version') != self.reader_version or sha in self.resolved:
                continue
            try:
                effective = effective_evidence(raw, self.allowed)
                if raw.get('verified_summary') and raw['source'] != 'seed_reconstruction' and not raw['complete']:
                    effective = from_verified_summary(raw, effective, raw['verified_summary'], self.allowed) or effective
            except (KeyError, TypeError, ValueError, AttributeError):
                # Damage to optional attachments must not discard unrelated bindings.
                continue
            # Background discovery will revalidate external score files. Seed/retry
            # and tracker-only records don't depend on the summary revision.
            revision = -1 if raw.get('summary_identity') and not raw['complete'] else 0
            self.resolved[sha] = (revision, effective)

    def valid(self, result):
        if isinstance(result, dict) and result.get('source') == 'seed_reconstruction':
            conflict = 'seed_tracker_conflict' in result.get('warnings', ())
            if not result.get('mutators'):
                return False
            if result.get('reader_version') == self.reader_version:
                if result.get('seed_tier') not in ('validated', 'extended') or result.get('complete') == conflict:
                    return False
            elif not result.get('complete'):
                return False
        return (isinstance(result, dict) and type(result.get('complete')) is bool
                and result.get('source') in ('retry_indexes', 'seed_reconstruction', 'tracker_units',
                                             'tracker_events', 'unknown', 'tracker_error')
                and (result.get('source') != 'tracker_error' or
                     (isinstance(result.get('summary_identity'), dict) and result.get('mutators') == []))
                and isinstance(result.get('mutators'), list)
                and all(isinstance(n, str) and n in self.allowed for n in result['mutators'])
                and (not result['complete'] or
                     (result['source'] in ('retry_indexes', 'seed_reconstruction') and bool(result['mutators'])))
                and isinstance(result.get('retry_indexes'), list)
                and isinstance(result.get('evidence'), list))

    def lookup(self, file, expected_hash=None):
        """Stat-only lookup for Qt callbacks; never decode a replay on Qt."""
        try:
            path = Path(file)
            key = os.path.normcase(os.path.abspath(path))
        except (OSError, TypeError, ValueError):
            return None
        with self.lock:
            cached = self.bindings.get(key)
        if cached is None:
            return None
        try:
            stamp = signature(path)
        except (OSError, ValueError):
            stamp = None
        with self.lock:
            if cached != self.bindings.get(key):
                return None
            if stamp != cached[0]:
                self.paths.pop(key, None)
                return None
            if expected_hash and cached[1] != expected_hash:
                return None
            self.paths[key] = cached
            result = self.resolved.get(cached[2], (None, None))[1]
            return dict(result, mutators=list(result['mutators'])) if result else None

    def binding_changed(self, file, expected_md5):
        """Let the replay manifest invalidate its weaker timestamp-only MD5."""
        if not file:
            return False
        key = os.path.normcase(os.path.abspath(file))
        with self.lock:
            binding = self.bindings.get(key)
        if binding is None:
            return False
        try:
            return binding[1] != expected_md5 or signature(Path(file)) != binding[0]
        except OSError:
            return True

    def read(self, record):
        """Hash, decode and bind evidence to stable contents, on a worker."""
        path = Path(record.file)
        try:
            stamp = signature(path)
            key = os.path.normcase(os.path.abspath(path))
            revision = self.summaries.revision if self.summaries is not None else 0
            with self.lock:
                previous = self.bindings.get(key)
                if previous and previous[0] == stamp and previous[1] == record.hash:
                    identity = previous[2]
                    self.paths[key] = previous
                    self.binding_hits += 1
                    ready = self.resolved.get(identity)
                    if ready is not None and (ready[0] == revision or
                            not self.records[identity].get('summary_identity') or
                            self.records[identity]['source'] in ('seed_reconstruction', 'retry_indexes')):
                        return ready[1]
                else:
                    self.paths.pop(key, None)
                    identity = None
            if identity is None:
                self.hash_reads += 1
                md5, identity = hash_replay(path)
                if signature(path) != stamp or md5 != record.hash:
                    return None
            with self.lock:
                result = self.records.get(identity)
            if result and result.get('replay_md5') not in (None, record.hash):
                result = None
            if result is None or result.get('reader_version') != self.reader_version:
                previous_result = result or {}
                reader = self.reader
                if reader is None:
                    from .replay_factors import read_replay_factors
                    reader = read_replay_factors
                build = getattr(record, 'build', None)
                protocol = build.get('protocol_build') if isinstance(build, dict) else None
                # v3/v4 tracker evidence is reusable when the new content gate
                # rejects an unchanged file. Previous seed lists require revalidation.
                upgrading = previous_result.get('reader_version') in (3, 4)
                excluded = (migration_exclusion(previous_result, build)
                            if upgrading and previous_result['source'] != 'seed_reconstruction' else None)
                if excluded:
                    result = dict(previous_result, seed_status=excluded)
                else:
                    self.decode_calls += 1
                    options = {'previous_result': previous_result} if upgrading else {}
                    result = reader(str(path), protocol_build=protocol, **options)
                if (previous_result.get('source') == 'seed_reconstruction' and not result['complete']):
                    result = dict(result, previous_seed_mutators=previous_result['mutators'])
                result = dict(result, reader_version=self.reader_version, replay_md5=record.hash)
                if result.get('seed_status') in CONTENT_REJECTIONS:
                    result['content_revision'] = content_revision()
                if not self.valid(result):
                    raise ValueError('Invalid replay factor reader result')
                if 'seed_tracker_conflict' in result.get('warnings', ()):
                    for observation in result['evidence']:
                        if observation.get('type') == 'seed_tracker_conflict':
                            self.log('seed_tracker_conflict: ' + path.name + ' · ' +
                                     ', '.join(observation['tracker_only']))
                if 'verified_icons' in previous_result:
                    result['verified_icons'] = previous_result['verified_icons']
            if result.get('replay_md5') is None:
                result = dict(result, replay_md5=record.hash)
            seed_result = result['source'] == 'seed_reconstruction'
            effective = effective_evidence(result, self.allowed)
            summary_key = result.get('summary_identity')
            if not seed_result and not result['complete'] and summary_key and self.summaries is not None:
                match = self.summaries.lookup_identity(summary_key)
                saved = result.get('verified_summary')
                if (not match and isinstance(saved, dict) and result.get('replay_md5') == record.hash
                        and isinstance(saved.get('summary_sha256'), str) and len(saved['summary_sha256']) == 64
                        and all(c in '0123456789abcdef' for c in saved['summary_sha256'])
                        and saved.get('seed') == summary_key['seed']
                        and self.summaries.proof_files_absent(summary_key, saved['summary_sha256'])):
                    match = saved
                if match:
                    scored = from_verified_summary(result, effective, match, self.allowed)
                    if scored:
                        result = dict(result, verified_summary=match)
                        effective = scored
                    else:
                        self.log('Summary conflicts with replay factor evidence for ' + str(path))
                if saved and (not effective or effective.get('source') != 'score_summary'):
                    result = dict(result)
                    result.pop('verified_summary', None)
                    previous_summary = from_verified_summary(result, effective, saved, self.allowed)
                    if previous_summary:
                        result['previous_summary_mutators'] = previous_summary['mutators']
                        effective = dict(effective or result, previous_summary_mutators=previous_summary['mutators'])
            if signature(path) != stamp:
                return None
            with self.lock:
                if self.records.get(identity) != result:
                    self.records[identity] = result
                    self.dirty = True
                binding = (stamp, record.hash, identity)
                if self.bindings.get(key) != binding:
                    self.bindings[key] = binding
                    self.dirty = True
                self.paths[key] = binding
                self.resolved[identity] = (revision, effective)
            return effective
        except CancelledError:
            return None
        except Exception as exc:
            self.log('Replay factor read failed for ' + str(path) + ': ' + str(exc))
            return None

    def share_identity(self, event, archive):
        """Reuse the worker hash for the archive's own stable-file check."""
        try:
            path = Path(event.get('file'))
            stamp = signature(path)
            key = os.path.normcase(os.path.abspath(path))
            with self.lock:
                cached = self.paths.get(key)
                if (cached and cached[0] == stamp
                        and (not event.get('hash') or cached[1] == event['hash'])):
                    archive.hashes[key] = (stamp, cached[2], cached[1])
        except (OSError, TypeError, ValueError):
            pass

    @staticmethod
    def eligible(record):
        return (getattr(record, 'brutal_plus', 0) and not getattr(record, 'extension', 0)
                and not getattr(record, 'weekly', False))

    @staticmethod
    def project(record, evidence):
        # The upstream mutators column denotes a complete list. Partial names
        # and conflicts are displayed by ReplayFactorResolver with their status.
        if evidence and evidence['complete']:
            names = tuple(evidence['mutators']) if isinstance(record.mutators, tuple) else list(evidence['mutators'])
            if record.mutators != names:
                return record._replace(mutators=names)
        elif (evidence and record.mutators and
              ('seed_tracker_conflict' in evidence.get('warnings', ()) or
               tuple(record.mutators) == tuple(evidence.get('previous_seed_mutators', ())) or
               tuple(record.mutators) == tuple(evidence.get('previous_summary_mutators', ())))):
            return record._replace(mutators=type(record.mutators)())
        return record

    def apply_cached(self, records):
        """Enrich the startup projection in place before any replay or summary scan."""
        changed = 0
        for i, record in enumerate(records):
            if not self.eligible(record):
                continue
            evidence = self.lookup(record.file, record.hash)
            updated = self.project(record, evidence)
            if (evidence is None and record.mutators and self.binding_changed(record.file, record.hash)
                    and os.path.isfile(record.file)):
                # This pathname now holds different bytes. Keep the original
                # disk binding for manifest invalidation and retain offline history.
                updated = record._replace(mutators=type(record.mutators)())
            if updated is not record:
                records[i] = updated
                changed += 1
        return changed

    def reconcile(self, records, should_stop=None):
        result = list(records)
        since = 0
        next_save = 0.0
        try:
            if should_stop and should_stop():
                return result
            self.refresh_summaries()
            for i, record in enumerate(result):
                if should_stop and should_stop():
                    break
                if not self.eligible(record):
                    continue
                result[i] = self.project(record, self.read(record))
                if self.dirty:
                    since += 1
                    if since >= 16 or time.monotonic() >= next_save:
                        self.save()
                        since = 0
                        next_save = time.monotonic() + 1.0
        finally:
            self.save()
        return result

    def refresh_summaries(self):
        if self.summaries is None:
            return False
        previous = self.summaries.revision
        self.summaries.refresh()
        return self.summaries.revision != previous

    def save(self):
        with self.save_lock:
            with self.lock:
                if not self.dirty or not self.writable:
                    return
                # Entries are published by replacement, never edited in place.
                data = dict(version=1, reader_version=self.reader_version, records=self.records.copy(),
                            binding_version=1, paths=self.bindings.copy())
                self.dirty = False
            temporary = self.path.with_name(self.path.name + '.tmp-' + uuid.uuid4().hex)
            try:
                payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
                with temporary.open('x', encoding='utf-8') as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path)
            except OSError as exc:
                with self.lock:
                    self.dirty = True
                self.log('Could not save replay factor evidence: ' + str(exc))


class ReplayFactorResolver:
    """Use explicit game slots first, then combine replay-bound observations."""
    def __init__(self, archive, index):
        self.archive, self.index = archive, index

    def enrich(self, event, live_cache, now):
        if not isinstance(event, dict) or not event.get('replaydata'):
            return event
        if event.get('scoArchivedReplay'):
            # The saved MD5 identifies this record, but its original pathname can now
            # contain another match. Its saved names are the only evidence available here.
            return dict(event, scoFactorSource='archive_cache',
                        scoFactorStatus='历史记录' if event.get('mutators') else '未录',
                        scoFactorNote='仅显示历史记录中已保存的因子。匹配的录像文件缺失。')
        if event.get('extension') or event.get('weekly'):
            return self.archive.enrich(event, live_cache, now)
        try:
            if float(event.get('B+', 0)) <= 0:
                return self.archive.enrich(event, live_cache, now)
        except (ValueError, TypeError):
            return event
        evidence = self.index.lookup(event.get('file'), event.get('hash'))
        # Historical complete lists are already validated by index.lookup.
        # New-replay events still reach the archive to consume a matched live session.
        if evidence and (not evidence['complete'] or event.get('newReplay') is True):
            self.index.share_identity(event, self.archive)
        # A vendor cache is not proof. Its names must be re-read from this file,
        # or come from the separately verified live-observation archive.
        base = dict(event, mutators=[])
        if evidence and evidence['source'] == 'seed_reconstruction':
            tier = evidence['seed_tier']
            conflict = 'seed_tracker_conflict' in evidence.get('warnings', ())
            note = '根据录像随机种子复算。'
            if tier == 'validated':
                note += '此版本/地图组合已用参考录像核验。'
            else:
                note += '此版本/地图组合尚无游戏内标准答案。'
            if conflict:
                note += '录像事件与复算名单冲突，待核对。'
            base.update(mutators=list(evidence['mutators']), scoFactorsComplete=not conflict,
                        scoFactorSource=evidence['source'], scoSeedTier=tier,
                        scoFactorStatus='待核对' if conflict else '种子复算', scoFactorNote=note)
            return self.archive.enrich(base, live_cache, now) if event.get('newReplay') is True else base
        if evidence and evidence['complete']:
            descriptions = {
                'score_summary': ('结算记录', '来源：同局双方结算的四个因子编号槽。'),
                'retry_indexes': ('录像编号', '来源：录像写入的重试因子编号。'),
                'pool_limit': ('已核全', '已核对本局地图和模组版本。已识别因子达到该难度的因子数量或点数上限。'),
                'screenshot': ('实战截图', '来源：已与本局核对的完整实战因子图标栏。'),
            }
            status, note = descriptions[evidence['source']]
            base.update(mutators=list(evidence['mutators']), scoFactorsComplete=True,
                        scoFactorSource=evidence['source'], scoFactorStatus=status, scoFactorNote=note)
            return self.archive.enrich(base, live_cache, now) if event.get('newReplay') is True else base
        enriched = self.archive.enrich(base, live_cache, now)
        if enriched.get('mutators'):
            observed = list(dict.fromkeys([*enriched['mutators'], *((evidence or {}).get('mutators', []))]))
            if evidence and evidence.get('pool_proof'):
                combined = resolved_observations(dict(evidence, mutators=observed), self.index.allowed)
                if combined and combined['source'] == 'pool_limit':
                    return dict(enriched, mutators=observed, scoFactorsComplete=True, scoFactorSource='pool_limit',
                                scoFactorStatus='已核全', scoFactorNote='实战图标与录像事件已达到本局难度的因子数量或点数上限。')
            return dict(enriched, mutators=observed, scoFactorsComplete=False, scoFactorSource='live_archive',
                        scoFactorStatus='实战已识别', scoFactorNote='来源：本局实战图标和录像事件。可能还有未识别的因子。')
        if evidence and evidence['mutators']:
            return dict(base, mutators=list(evidence['mutators']), scoFactorsComplete=False,
                        scoFactorSource=evidence['source'], scoFactorStatus='部分识别',
                        scoFactorNote=('已从本局实战截图中核对可见图标。其余因子未知。' if evidence['source'] == 'screenshot'
                                       else '录像中有这些因子专属的单位或科技升级事件，其余因子未知。'))
        return dict(base, scoFactorsComplete=False, scoFactorSource='unknown' if evidence else 'pending',
                    scoFactorStatus='未录' if evidence else '待读取')
