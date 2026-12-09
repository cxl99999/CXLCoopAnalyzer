"""Headless subset of upstream SCOFunctions.HelperFunctions (no PyQt/requests)."""
import datetime
import hashlib
import os
import traceback
from typing import Optional, Union

from SCOFunctions.MLogging import Logger

logger = Logger('HELP', Logger.levels.INFO)


def get_hash(file: str, sha: bool = False) -> Optional[str]:
    """Returns MD5/SHA3-256 file hash for a file (matches upstream SCO)."""
    if not os.path.exists(file):
        return None
    try:
        with open(file, "rb") as f:
            bytesread = f.read()
            if sha:
                return hashlib.sha3_256(bytesread).hexdigest()
            return hashlib.md5(bytesread).hexdigest()
    except Exception:
        logger.error(traceback.format_exc())
        return None


def get_region(handle: str) -> str:
    try:
        region_dict = {1: 'NA', 2: 'EU', 3: 'KR', 5: 'CN', 98: 'PTR'}
        s = handle.split("-S2-")[0]
        return region_dict.get(int(s), "?")
    except Exception:
        return "?"


def strtime(t: Union[int, float], show_seconds: bool = False) -> str:
    """Returns formatted string: X years Y days Z hours W minutes."""
    t = max(0, float(t))
    years, delta = divmod(t, 31557600)
    days, delta = divmod(delta, 86400)
    hours, delta = divmod(delta, 3600)
    minutes, seconds = divmod(delta, 60)

    s = []
    if years:
        s.append(f"{years:.0f} years")
    if days:
        s.append(f"{days:.0f} days")
    if hours:
        s.append(f"{hours:.0f} hours")
    if minutes or not show_seconds:
        s.append(f"{minutes:.0f} minutes")
    if show_seconds:
        s.append(f"{seconds:.0f} seconds")
    return " ".join(s)


def get_time_difference(date: str) -> str:
    """Returns time difference from now in SCO format (e.g. '2 days 3 hours ago')."""
    if not date:
        return ""
    now = datetime.datetime.now()
    try:
        game_time = datetime.datetime.strptime(date, '%Y:%m:%d:%H:%M:%S')
    except Exception:
        return ""
    delta = (now - game_time).total_seconds()
    return f"{strtime(delta)} ago"
