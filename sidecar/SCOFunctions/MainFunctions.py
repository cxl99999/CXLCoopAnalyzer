"""Headless subset of upstream SCOFunctions.MainFunctions for MassReplayAnalysis."""
import os
from typing import Any, List, Set, Tuple

from SCOFunctions.MLogging import Logger

logger = Logger('MAIN', Logger.levels.INFO)


def find_replays(directory: str) -> Set[str]:
    replays = set()
    if not directory or not os.path.isdir(directory):
        return replays
    for root, _dirs, files in os.walk(directory):
        for file in files:
            if file.lower().endswith('.sc2replay'):
                replays.add(os.path.join(root, file))
    return replays


def names_fallback(handles: Set[str], replays: List[Any]) -> Set[str]:
    shandles = set(handles)
    snames = set()
    for r in replays:
        if not shandles:
            break
        for p in (1, 2):
            try:
                if r.players[p]['handle'] in shandles:
                    snames.add(r.players[p]['name'])
                    shandles.discard(r.players[p]['handle'])
            except Exception:
                continue
    return snames


def find_names_and_handles(ACCOUNTDIR: str, replays: Any = None) -> Tuple[Set[str], Set[str]]:
    folder = ACCOUNTDIR
    while folder:
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        if 'StarCraft' in parent:
            folder = parent
        else:
            break

    handles = set()
    names = set()
    if folder and os.path.isdir(folder):
        for root, directories, files in os.walk(folder):
            for directory in directories:
                if (directory.count('-') >= 3
                        and r'\Banks' not in root
                        and 'Crash' not in directory
                        and 'Desync' not in directory
                        and 'Error' not in directory):
                    handles.add(directory)
            for file in files:
                if file.endswith('.lnk') and '_' in file and '@' in file:
                    names.add(file.split('_')[0])

    if not names and handles and replays is not None:
        if isinstance(replays, dict):
            parsed = [v.get('replay_dict', {'parser': None}).get('parser', None) for v in replays.values() if v is not None]
            parsed = [r for r in parsed if r is not None]
            names = names_fallback(handles, parsed)
        elif isinstance(replays, (list, tuple)):
            names = names_fallback(handles, list(replays))

    return names, handles
