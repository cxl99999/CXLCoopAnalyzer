"""Windows-aware replay discovery shared by the library, watcher and file picker."""
import json
import os
from pathlib import Path
import stat
import time
import traceback
from tempfile import NamedTemporaryFile


# Cloud Files API flags. A hydrated file can still be a reparse point.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000


def is_replay(path):
    return os.fspath(path).lower().endswith('.sc2replay')


def online_file(info):
    return stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & CLOUD_ONLY


def file_status(path):
    try:
        info = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return 'missing'
    except OSError:
        return 'unavailable'
    if not stat.S_ISREG(info.st_mode):
        return 'missing'
    return 'local' if online_file(info) else 'cloud'


def replay_entries(root):
    """Yield local regular files and their metadata without opening file contents."""
    folders = [os.path.normpath(root)] if root else []
    visited = set()
    while folders:
        folder = folders.pop()
        try:
            identity = os.path.normcase(os.path.realpath(folder))
            if identity in visited:
                continue
            visited.add(identity)
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            folders.append(entry.path)
                        elif is_replay(entry.name):
                            info = entry.stat()
                            if online_file(info):
                                yield entry.path, info
                    except OSError:
                        continue
        except OSError:
            continue


def find_replays(root):
    return {path for path, _ in replay_entries(root)}


def file_stamp(info):
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def navigation_index(root):
    entries = sorted(replay_entries(root), key=lambda pair: (pair[1].st_mtime, pair[0]))
    return {path: {'created': info.st_mtime, '_stamp': file_stamp(info)} for path, info in entries}


def bind_navigation_hashes(main, store):
    """Only mark bytes seen by the watcher. A background scan can finish first."""
    with main.lock:
        seen = main.__dict__.setdefault('_startup_seen_hashes', set())
        for path, entry in main.AllReplays.items():
            cached = store.hash_cache.get(os.path.normcase(os.path.abspath(path)))
            if cached and cached[0] == entry.get('_stamp'):
                seen.add(cached[1])


def check_replays(main):
    """Feed discovered replays to SCO's live analysis and session overlay."""
    while not main.APP_CLOSING:
        for path, info in replay_entries(main.SM.settings['account_folder']):
            stamp = file_stamp(info)
            with main.lock:
                previous = main.AllReplays.get(path)
                if previous is not None and previous.get('_stamp') == stamp:
                    continue
            replay = {}
            try:
                digest = main.get_hash(path)
                if not digest or file_stamp(os.stat(path)) != stamp:
                    continue
                with main.lock:
                    seen = main.__dict__.setdefault('_startup_seen_hashes', set())
                    already_seen = digest in seen
                if not already_seen and time.time() - info.st_mtime < 60:
                    replay = main.parse_and_analyse_replay(path, main.PLAYER_HANDLES)
                    if file_stamp(os.stat(path)) != stamp:
                        continue
                with main.lock:
                    seen.add(digest)
                    # A replaced file must not retain the previous replay_dict.
                    main.AllReplays[path] = {'created': info.st_mtime, '_stamp': stamp,
                                             '_detected': time.monotonic()}
                if not replay:
                    continue
                if len(replay) > 1 and (replay.get('mainCommander') or replay.get('allyCommander')):
                    # The parser carries a filename; use the digest we already
                    # verified so a completed game and its Games row match.
                    event = dict(replay, hash=digest, newReplay=True, fastest=False)
                    with main.lock:
                        main.session_games[replay['result']] += 1
                        if main.SM.settings.get('show_session'):
                            event.update(main.session_games)
                    if main.SM.settings.get('show_random_on_overlay'):
                        event.update(main.RNG_COMMANDER)
                    if (main.CAnalysis is not None and '[MM]' not in os.path.basename(path)
                            and replay['parser']['isBlizzard']):
                        event['fastest'] = main.CAnalysis.check_for_record(replay)
                    main.sendEvent(event)
                with main.lock:
                    main.ReplayPosition = list(main.AllReplays).index(path)
            except OSError:
                continue  # Incomplete copy or a path moved while it was being read.
            except Exception:
                main.logger.error(traceback.format_exc())
            if replay and len(replay) > 1:
                main.upload_to_aom(path, replay)
                return replay
        for _ in range(max(1, int(main.SM.settings['replay_check_interval']))):
            time.sleep(0.5)
            if main.APP_CLOSING:
                return None


def manual_replay(path, main, report, private_parser=None):
    from .localization import tr
    if not is_replay(path):
        report(tr('Select a .SC2Replay file.'))
        return
    path = Path(os.path.normpath(path))
    result = private_parser(str(path)) if private_parser else main.show_overlay(str(path), add_replay=False)
    if isinstance(result, dict):
        from .data_paths import state_root
        exports = state_root() / 'data' / 'exports'
        exports.mkdir(parents=True, exist_ok=True)
        digest = result.get('hash') or main.get_hash(str(path))
        destination = exports / (path.stem + '-' + str(digest)[:12] + '.json')
        temp = None
        try:
            with NamedTemporaryFile('w', encoding='utf-8', dir=exports, delete=False) as stream:
                temp = Path(stream.name)
                json.dump(result, stream, indent=2)
            os.replace(temp, destination)
        except (OSError, TypeError, ValueError) as exc:
            report(tr('Replay opened. Could not save analysis to {path} ({reason}).').format(path=destination, reason=exc))
        finally:
            if temp:
                temp.unlink(missing_ok=True)
    elif result == 'Error':
        report(tr('Could not parse the selected replay.'))


def install(main, analysis, tab):
    main.find_replays = analysis.find_replays = find_replays
    main.initialize_AllReplays = navigation_index
    main.check_replays = lambda: check_replays(main)

    def select_replay(self, checked=False):
        from .localization import language, tr
        dialog = tab.QtWidgets.QFileDialog()
        if language() == 'zh':
            dialog.setWindowTitle(tr('Select a replay file'))
        dialog.setFileMode(tab.QtWidgets.QFileDialog.ExistingFile)
        if dialog.exec_():
            history = getattr(self.p, 'replay_overlay', None)
            manual_replay(dialog.selectedFiles()[0], main,
                          lambda msg: self.p.sendInfoMessage(msg, color=tab.MColors.msg_failure),
                          private_parser=history.parse_selected_file if history else None)

    tab.MainTab.parse_replay = tab.catch_exceptions(tab.logger)(select_replay)
