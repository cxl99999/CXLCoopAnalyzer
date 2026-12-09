"""Overlay shortcuts, team colors and the one-time upgrade of saved preferences."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


DEFAULTS = {
    'hotkey_show/hide': 'Ctrl+\\',
    'hotkey_show': None,
    'hotkey_hide': None,
    'hotkey_newer': None,
    'hotkey_older': None,
    'hotkey_winrates': None,
    'performance_hotkey': None,
    'color_player1': '#00BB00',
    'color_player2': '#FFFF00',
}
_PREVIOUS = {
    'hotkey_show/hide': 'Ctrl+Shift+*',
    'hotkey_newer': 'Ctrl+Alt+/',
    'hotkey_older': 'Ctrl+Alt+*',
    'hotkey_winrates': 'Ctrl+Alt+-',
    'color_player1': '#0080F8',
    'color_player2': '#00D532',
}
UPGRADE_FLAG = 'overlay_defaults_migrated'
BACKUP_NAME = 'Settings.before-overlay-defaults.json'


def _replace(path, contents):
    with NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', suffix='.tmp', delete=False) as stream:
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def migrate_saved_preferences(filename):
    """Run under the profile mutex, before SCO merges missing settings with defaults."""
    path = Path(filename)
    try:
        original = path.read_bytes()
    except FileNotFoundError:
        return  # The loader writes the new defaults, including the upgrade flag.
    try:
        values = json.loads(original)
    except (ValueError, UnicodeError):
        return  # SCO's loader handles invalid settings and retains the original.
    if not isinstance(values, dict) or values.get(UPGRADE_FLAG) is True:
        return

    backup = path.with_name(BACKUP_NAME)
    if not backup.exists():
        _replace(backup, original)
    for key, old in _PREVIOUS.items():
        value = values.get(key)
        if key.startswith('color_') and isinstance(value, str):
            value = value.upper()
        if value == old:
            values[key] = DEFAULTS[key]
    values[UPGRADE_FLAG] = True
    _replace(path, json.dumps(values, indent=2).encode('ascii'))
