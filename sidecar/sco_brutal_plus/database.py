"""Current-file replay database plus an independent, cumulative history cache."""
from pathlib import Path
import functools
import json
import os
import pickle
import threading
import time
import uuid

from .replay_files import online_file, replay_entries, file_status


def normalized(path):
    return os.path.normcase(os.path.abspath(path))


def cooperative(record):
    try:
        return (len(record.players) > 2 and all(record.players[p].get('commander')
                for p in (1, 2)) and '[MM]' not in str(record.file))
    except (AttributeError, TypeError, IndexError, KeyError):
        return False


def atomic_write(path, records):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp-' + uuid.uuid4().hex)
    try:
        with temporary.open('xb') as stream:
            pickle.dump(records, stream, pickle.HIGHEST_PROTOCOL)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


class ShutdownRequested(Exception):
    """Private cancellation between database phases, before publishing a generation."""


class ReplayDatabase:
    def __init__(self, analysis, root, module, factor_index=None, on_cached=None, stopping=None):
        self.analysis, self.root, self.module = analysis, root, module
        self.factor_index = factor_index
        self.on_cached = on_cached
        self.stopping = stopping if stopping is not None else threading.Event()
        self.committed = False
        self.history_path = Path(analysis.cachefile).with_name('cache_overall_stats_history')
        self.records = {}
        self.records_lock = threading.RLock()
        self.io_lock = threading.Lock()
        # Only worker operations take this long-running lock. UI update_data and
        # live-game add_parsed_replay must never wait for a full analysis here.
        self.work = threading.RLock()
        self.hash_cache = {}
        self.skip_hashes = set()
        # Unlike non-co-op content, a rejection may be path-specific (e.g. [MM]).
        self.rejected_files = {}
        self.manifest = Path(analysis.cachefile).parent / 'data' / 'replay_files.json'
        self.files = {}
        self.copy_stamp = None
        self.navigation_snapshot = (0.0, {})
        self.last_token = None
        self.revision, self.saved_revision = 0, -1
        self.loaded = self.ready = False

    def check_running(self):
        if self.stopping.is_set():
            raise ShutdownRequested()

    def read(self, path):
        if not Path(path).exists():
            return []
        record_type = self.module.replay_data
        class Reader(pickle.Unpickler):
            def find_class(self, module, name):
                if (module, name) == (record_type.__module__, record_type.__name__):
                    return record_type
                raise ValueError(f'Unexpected replay cache type: {module}.{name}')
        with open(path, 'rb') as stream:
            records = Reader(stream).load()
        if not isinstance(records, list) or not all(isinstance(r, record_type) for r in records):
            raise ValueError(f'Invalid replay database; left unchanged: {path}')
        return records

    def read_or_recover(self, path, fallbacks=(), log=lambda message: None):
        """Like read(), but a damaged file is set aside and replaced from the first good fallback.

        Returns (records, recovered). Only damaged contents are handled here: a file that
        cannot be opened (locked, no permission) still raises and is left alone.
        """
        path = Path(path)
        try:
            return self.read(path), False
        except OSError:
            raise
        except Exception as exc:
            size = path.stat().st_size
            aside = path.with_name(f'{path.name}.corrupt_{time.strftime("%Y%m%d_%H%M%S")}_{time.time_ns()}')
            os.replace(path, aside)
            log(f'{path.name} is damaged ({type(exc).__name__}: {exc}, {size} bytes), kept as {aside.name}')
        for source in fallbacks:
            try:
                records = self.read(source)
                if Path(source) == self.history_path:  # Keeps every game ever seen.
                    records = [r for r in records if os.path.isfile(r.file)]
            except Exception as exc:
                log(f'{Path(source).name} cannot replace it ({type(exc).__name__}: {exc})')
                continue
            if records:
                log(f'Recovered {len(records)} games from {Path(source).name}')
                return records, True
        log('No usable copy. Games are read again from the replay files.')
        return [], True

    def remember(self, records):
        with self.records_lock:
            occurrences = {}
            for record in records:
                # Preserve even duplicated original history rows. Their ordinal
                # is stable on reload; current projections deduplicate by hash.
                identity = (record.hash, normalized(record.file), record.date, record.map_name)
                ordinal = occurrences.get(identity, 0)
                occurrences[identity] = ordinal + 1
                key = identity + (ordinal,)
                previous = self.records.get(key)
                chosen = record
                if previous is not None:
                    quality = lambda r: (r.version, bool(r.full_analysis))
                    if quality(previous) > quality(record):
                        chosen = previous
                        if record.hash:
                            chosen = chosen._replace(file=record.file)
                if previous != chosen:
                    self.records[key] = chosen
                    self.revision += 1

    def snapshot(self):
        started = time.monotonic()
        entries = sorted(replay_entries(self.root), key=lambda entry: normalized(entry[0]))
        result, token, keep, stamps = {}, [], {}, {}
        for path, stat in entries:
            self.check_running()
            try:
                key = normalized(path)
                signature = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                cached = self.hash_cache.get(key)
                if (cached and cached[0] == signature and
                        (self.factor_index is None or not self.factor_index.binding_changed(path, cached[1]))):
                    rhash = cached[1]
                else:
                    rhash = self.module.get_hash(path)
                    after = os.stat(path)
                    if (not online_file(after) or
                            (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != signature):
                        continue
                # An unreadable file must never acquire another replay's cache.
                if not rhash:
                    continue
                keep[key] = (signature, rhash)
                result[key] = (path, rhash)
                stamps[path] = stat.st_mtime
                token.append((key, signature, rhash))
            except OSError:
                continue
        self.hash_cache = keep
        self.files = result
        self.navigation_snapshot = (started, stamps)
        return result, tuple(token)

    def load_manifest(self):
        try:
            info = json.loads(self.manifest.read_text(encoding='utf-8'))
            if (info['version'] != 1 or info['account'] != normalized(self.root)
                    or info['parser'] != self.module.REPLAY_DATA_VERSION):
                return
            hashes = {}
            for key, (stamp, digest) in info['files'].items():
                if (len(stamp) == 3 and all(type(v) == int for v in stamp)
                        and isinstance(digest, str) and len(digest) == 32):
                    hashes[key] = (tuple(stamp), digest)
            self.hash_cache = hashes
            self.rejected_files = {key: hashes[key] for key in info.get('rejected', ()) if key in hashes}
            self.skip_hashes = set(info['excluded']) & {v[1] for v in hashes.values()}
        except (OSError, TypeError, AttributeError, ValueError, KeyError):
            pass

    def save_manifest(self):
        # This is a disposable accelerator. The replay indexes remain authoritative.
        try:
            self.manifest.parent.mkdir(exist_ok=True)
            temporary = self.manifest.with_suffix('.tmp-' + uuid.uuid4().hex)
            temporary.write_text(json.dumps(dict(version=1, parser=self.module.REPLAY_DATA_VERSION,
                account=normalized(self.root), files=self.hash_cache, excluded=sorted(self.skip_hashes),
                rejected=[k for k, entry in self.rejected_files.items() if self.hash_cache.get(k) == entry]),
                ensure_ascii=False), encoding='utf-8')
            os.replace(temporary, self.manifest)
        except OSError:
            pass

    def parse_pending(self, add, paths, progress=None):
        self.check_running()
        parsed = self.analysis.parsed_replays | self.skip_hashes
        pending = []
        for path in paths:
            entry = self.files.get(normalized(path))
            if entry is None or entry[1] not in parsed:
                pending.append(path)
        if not pending:
            if not self.analysis.main_names and self.analysis.main_handles:
                self.analysis.main_names = self.module.names_fallback(
                    self.analysis.main_handles, self.analysis.ReplayDataAll)
            return
        before = set(self.analysis.parsed_replays)
        def remaining():
            for path in pending:
                if self.stopping.is_set():
                    return
                yield path
        add(self.analysis, remaining(), progress)
        self.check_running()
        known_games = {r.hash for r in self.analysis.ReplayDataAll}
        # Upstream adds a hash only after a successful parser result. Exceptions
        # and interrupted files stay eligible on the next verification.
        self.skip_hashes.update(self.analysis.parsed_replays - before - known_games)

    def project(self, files):
        by_hash = {}
        for path, rhash in files.values():
            by_hash.setdefault(rhash, []).append(path)
        best = {}
        with self.records_lock:
            records = list(self.records.values())
        for record in records:
            if (not record.hash or record.version != self.module.REPLAY_DATA_VERSION
                    or not cooperative(record) or record.hash not in by_hash):
                continue
            previous = best.get(record.hash)
            quality = lambda r: (r.version, bool(r.full_analysis),
                                 normalized(r.file) in files)
            if previous is None or quality(record) >= quality(previous):
                best[record.hash] = record
        active = []
        for rhash, record in best.items():
            paths = by_hash[rhash]
            selected = next((p for p in paths if normalized(p) == normalized(record.file)), paths[0])
            active.append(record._replace(file=selected))
        return active

    def apply(self, files):
        analysis = self.analysis
        with self.module.lock:
            self.remember(list(analysis.ReplayDataAll))
        # A historical row may regain media under another filename. Verify its
        # identity before publishing the new current-file projection.
        from .replay_library import refresh_match_headers
        refresh_match_headers(analysis)
        # Parsing tracker streams can take seconds. Never hold the lock used
        # by Qt rows or live-game callbacks while doing that work.
        current = self.project(files)
        if self.factor_index is not None:
            self.factor_index.apply_cached(current)
        with self.module.lock:
            self.remember(current)
            analysis.ReplayDataAll = current
            analysis.current_replays = {path for path, _ in files.values()}
            current_hashes = {rhash for _, rhash in files.values()}
            analysis.parsed_replays = (analysis.parsed_replays & current_hashes) | {
                r.hash for r in analysis.ReplayDataAll}
            analysis.update_data()

    def reconcile_factors(self):
        if self.factor_index is None or self.stopping.is_set():
            return
        with self.module.lock:
            previous = list(self.analysis.ReplayDataAll)
        updated = self.factor_index.reconcile(previous, should_stop=self.stopping.is_set)
        # Publish only changed rows, and keep concurrent additions or replacements.
        changed = {id(old): new for old, new in zip(previous, updated) if old is not new}
        if not changed:
            return
        with self.module.lock:
            # Preserve entries added by Qt while parsing the worker snapshot.
            self.analysis.ReplayDataAll = [changed.get(id(r), r) for r in self.analysis.ReplayDataAll]
            self.remember(self.analysis.ReplayDataAll)

    def load(self):
        # Read both successfully before writing either. A corrupt history file
        # must not be silently replaced by a smaller current-file cache.
        self.check_running()
        history = self.read(self.history_path)
        current = self.read(self.analysis.cachefile)
        self.remember(history)
        self.remember(current)
        self.load_manifest()
        files, token = self.snapshot()
        self.loaded = True
        self.apply(files)
        self.last_token = token
        self.check_running()
        if self.on_cached:
            self.on_cached(self.analysis)

    def save(self):
        if self.stopping.is_set() and not self.committed:
            return
        if not self.loaded:
            raise RuntimeError('Replay databases were not loaded; refusing to overwrite them')
        with self.io_lock:
            with self.module.lock:
                records = list(self.analysis.ReplayDataAll)
                self.remember(records)
                current = [r for r in records if cooperative(r) and r.hash
                           and r.file in self.analysis.current_replays and file_status(r.file) == 'local']
            with self.records_lock:
                history, revision = list(self.records.values()), self.revision
            # History commits first. A failure cannot destroy the only copy of
            # a historical record when the smaller primary cache is written.
            atomic_write(self.history_path, history)
            atomic_write(self.analysis.cachefile, current)
            self.save_manifest()
            self.saved_revision = revision
            self.committed = True

    def refresh(self, add_replays, force=False):
        if not self.loaded or not self.work.acquire(False):
            return False
        try:
            files, token = self.snapshot()
            self.check_running()
            summaries_changed = self.factor_index is not None and self.factor_index.refresh_summaries()
            with self.module.lock:
                self.remember(list(self.analysis.ReplayDataAll))
            from .replay_library import verified_copy_stamp
            stamp = verified_copy_stamp(self.analysis)
            if (not force and not summaries_changed and token == self.last_token
                    and self.revision == self.saved_revision and stamp == self.copy_stamp):
                if getattr(self, 'retry_match_headers', False):
                    from .replay_library import refresh_match_headers
                    return refresh_match_headers(self.analysis)
                return False
            self.check_running()
            self.committed = False
            self.apply(files)
            add_replays(self.analysis, self.analysis.current_replays)
            self.check_running()
            self.analysis.update_data()
            self.save()
            self.analysis.name_handle_dict = {}
            self.analysis.update_name_handle_dict()
            self.last_token = token
            self.copy_stamp = stamp
            return True
        except ShutdownRequested:
            return False
        finally:
            self.work.release()


def install(module, factor_index=None, on_cached=None, stopping=None):
    cls = module.mass_replay_analysis
    if getattr(cls, '_sco_current_database', False):
        return
    original_init, original_add = cls.__init__, cls.add_replays
    original_update, original_account = cls.update_data, cls.update_accountdir
    original_parsed = cls.add_parsed_replay
    original_valid = cls.replay_entry_valid

    def valid(self, record):
        accepted = original_valid(self, record)
        if accepted and getattr(self, '_current_database', None) is not None:
            # All new rows pass through this parser validation before becoming
            # visible, including live events that arrive between directory scans.
            from .replay_library import identify_new_record
            identify_new_record(self, record)
        return accepted

    def init(self, ACCOUNTDIR):
        original_init(self, ACCOUNTDIR)
        self._current_database = ReplayDatabase(self, ACCOUNTDIR, module, factor_index, on_cached, stopping)

    def load(self):
        self._current_database.load()

    def save(self):
        self._current_database.save()

    def update(self, showAll=False):
        # Called inside the vendor's non-reentrant lock: do not acquire it here.
        original_update(self, showAll)
        self.ReplayData = [r for r in self.ReplayData if cooperative(r) and r.hash
                           and r.file in self.current_replays and file_status(r.file) == 'local']
        # Reopen completed libraries with their unit and Amon statistics already available.
        self.full_analysis_finished = bool(self.ReplayDataAll) and all(r.full_analysis for r in self.ReplayDataAll)

    def initialize(self, progress_callback=None):
        store = self._current_database
        with store.work:
            try:
                self.load_cache()
                store.parse_pending(original_add, self.current_replays, progress_callback)
                self.check_if_replaydata_are_valid()
                store.reconcile_factors()
                store.check_running()
                self.update_data()
                self.update_name_handle_dict()
                from .replay_library import verified_copy_stamp
                store.copy_stamp = verified_copy_stamp(self)
                store.check_running()
                self.save_cache()
                store.ready = store.committed
                return store.ready
            except ShutdownRequested:
                return False

    def worker_guard(original):
        @functools.wraps(original)
        def guarded(self, *args, **kwargs):
            store = self._current_database
            with store.work:
                store.remember(list(self.ReplayDataAll))
                try:
                    return original(self, *args, **kwargs)
                finally:
                    store.reconcile_factors()
                    store.remember(list(self.ReplayDataAll))
        return guarded

    def add(self, replays, progress_callback=None):
        return self._current_database.parse_pending(original_add, replays, progress_callback)

    def account(self, ACCOUNTDIR):
        store = self._current_database
        with store.work:
            store.root = ACCOUNTDIR
            files, token = store.snapshot()
            store.apply(files)
            result = original_account(self, ACCOUNTDIR)
            store.last_token = token
            return result

    def add_parsed(self, input_data):
        result = original_parsed(self, input_data)
        if result is not None:
            # This callback can run on Qt while basic parsing runs in a worker.
            # Keep the result independently even if the vendor replaces its list.
            self._current_database.remember([result])
        return result

    cls.__init__, cls.load_cache, cls.save_cache = init, load, save
    cls.update_data, cls.initialize, cls.update_accountdir = update, initialize, account
    cls.add_parsed_replay = add_parsed
    cls.replay_entry_valid = valid
    cls.add_replays = add
    for name in ('add_replays', 'redo_analysis', 'run_full_analysis'):
        setattr(cls, name, worker_guard(getattr(cls, name)))
    cls._sco_current_database = True
