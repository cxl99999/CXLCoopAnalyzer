"""Application data, read-only resources and one-time profile import."""
import ctypes
import json
import os
import shutil
import stat
from functools import lru_cache
from pathlib import Path

from .branding import APP_ID


# Earlier installations named the profile after the engine, distribution and channel.
OLD_ENGINE = 'sco'
OLD_DISTRIBUTION = 'cxl_ver'
OLD_CHANNEL = 'preview'
OLD_PROFILE = '_'.join((OLD_ENGINE, OLD_DISTRIBUTION, OLD_CHANNEL))
OLD_DATA = OLD_CHANNEL + '_data'
IMPORT_MARKER = '.profile-import.json'

INDEX_FILES = (
    'cache_overall_stats', 'cache_overall_stats_history', 'cache_replay_factors.json',
    'cache_replay_factor_evidence.json',
)
ROOT_FILES = (*INDEX_FILES, 'Settings.json', 'Logs.txt', 'ChatLog.txt',
              'BrutalPlus_errors.log', 'window_hit_test.jsonl', 'replay_data_dump.json')

# Old settings and cache filenames used a numbered namespace. Only these
# documented fields are translated; unrelated application or user keys survive.
def _old_key(namespace, name):
    return f'dir{namespace}_{name}'


OLD_SETTINGS = {
    _old_key(1, 'selected_replay'): 'selected_replay',
    _old_key(4, 'show_games_without_replay'): 'show_games_without_replay',
    _old_key(18, 'window_placement'): 'window_placement',
    _old_key(20, 'hit_debug'): 'window_hit_debug',
    _old_key(23, 'capture_chosen'): 'capture_chosen',
}
OLD_FILES = {
    _old_key(1, 'kills.json'): 'kills.json',
    _old_key(4, 'files.json'): 'replay_files.json',
    _old_key(5, 'matches.json'): 'replay_matches.json',
}


@lru_cache(maxsize=1)
def state_root():
    folder = os.environ.get('LOCALAPPDATA', '')
    if not folder or not Path(folder).is_absolute():
        path = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 28, None, 0, path):
            raise OSError('Windows could not locate the local application data folder')
        folder = path.value
    return Path(folder) / APP_ID


def _linked(info):
    return (stat.S_ISLNK(info.st_mode) or
            bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _plain_path(path, predicate):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return not _linked(info) and predicate(info.st_mode)


def _settings_bytes(source, state):
    raw = source.read_bytes()
    try:
        settings = json.loads(raw)
    except (ValueError, UnicodeError):
        return raw
    if not isinstance(settings, dict):
        return raw
    for old, new in OLD_SETTINGS.items():
        if old in settings:
            settings.setdefault(new, settings.pop(old))
    capture = settings.get('screenshot_folder')
    if isinstance(capture, str) and capture:
        # Preserve explicit external locations. A relocated profile copy can
        # contain the absolute path of the machine where that copy was made.
        folder = Path(capture)
        for parent in (folder, *folder.parents):
            if parent.name.casefold() != OLD_PROFILE:
                continue
            relative = folder.relative_to(parent)
            if relative.parts and relative.parts[0].casefold() == OLD_DATA:
                settings['screenshot_folder'] = str(state / 'data' / Path(*relative.parts[1:]))
            break
    return (json.dumps(settings, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _copy_tree(source, target, old_data=False, in_browser=False):
    """Copy local regular files without following directory junctions or symlinks."""
    if not _plain_path(source, stat.S_ISDIR):
        return
    target.mkdir(exist_ok=True)
    with os.scandir(source) as entries:
        for entry in entries:
            name = entry.name
            info = entry.stat(follow_symlinks=False)
            if _linked(info):
                continue
            if in_browser and name in {'LOCK', 'LOG', 'LOG.old', 'SingletonLock', 'SingletonCookie',
                                      'SingletonSocket'}:
                # Chromium recreates its process locks and diagnostic logs.
                continue
            destination = target / (OLD_FILES.get(name, name) if old_data else name)
            if stat.S_ISDIR(info.st_mode):
                _copy_tree(Path(entry.path), destination,
                           in_browser=in_browser or name in {'web-storage', 'web-cache'})
            elif stat.S_ISREG(info.st_mode):
                shutil.copy2(entry.path, destination)


def initialize_profile(bundle, state):
    """Called by the process that owns the profile mutex, before opening any cache."""
    if state.exists():
        return
    state.parent.mkdir(parents=True, exist_ok=True)
    legacy = state.with_name(OLD_PROFILE)
    migrating = _plain_path(legacy, stat.S_ISDIR)
    origin = legacy if migrating else bundle
    from .startup_diagnostics import mark
    mark('profile.import.begin', source='previous_profile' if migrating else 'bundle')
    # Publish an entire profile with one directory rename. An interrupted copy
    # can be retried without exposing a partial settings file or evidence index.
    from tempfile import mkdtemp
    stage = Path(mkdtemp(dir=state.parent, prefix='.' + state.name + '-import-'))
    for name in INDEX_FILES:
        src = origin / name
        if _plain_path(src, stat.S_ISREG):
            shutil.copy2(src, stage / name)
    settings = origin / 'Settings.json'
    if _plain_path(settings, stat.S_ISREG):
        if migrating:
            (stage / settings.name).write_bytes(_settings_bytes(settings, state))
        else:
            shutil.copy2(settings, stage / settings.name)
    _copy_tree(origin / (OLD_DATA if migrating else 'data'), stage / 'data', old_data=migrating)
    (stage / 'data').mkdir(exist_ok=True)
    if migrating:
        _copy_tree(legacy / 'Layouts', stage / 'Layouts')
        (stage / IMPORT_MARKER).write_text('{"schema":1,"source":"previous-profile"}\n', encoding='utf-8')
    # Windows rename refuses to overwrite an existing directory, even an empty one.
    mark('profile.publish.begin')
    stage.rename(state)
    mark('profile.publish.end')


def install_engine_paths(bundle, state):
    """Install before the frozen modules bind truePath in 'from ... import' statements."""
    from SCOFunctions import MFilePath
    resource_path = MFilePath.truePath

    def true_path(name):
        relative = Path(name)
        if relative.parts and relative.parts[0].lower() == 'layouts':
            bundled = bundle / relative
            # SCO creates placeholder customization files when an incomplete
            # distribution lacks them. Never repair the distribution in place.
            if relative.as_posix().lower() in ('layouts/custom.css', 'layouts/custom.js') and not bundled.is_file():
                local = state / relative
                local.parent.mkdir(exist_ok=True)
                return str(local)
            return str(bundled)
        if (not relative.parts or relative.parts[0].lower() == 'updates' or
                name in (*ROOT_FILES, 'test_permission_file', 'install.bat')):
            return str(state / relative)
        return resource_path(name)

    MFilePath.truePath = true_path
