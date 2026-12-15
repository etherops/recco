"""Where recco keeps a household's own data, and what time it is.

    DATA       the history, the picks, the marks and the catalogs   (default: data/)
    WEB_DATA   what the web app loads from /data/                  (default: web/data/)

Set RECCO_HOME to a folder to keep all of it there instead, as <RECCO_HOME>/data and
<RECCO_HOME>/web-data. The demo household (scripts/demo.py) lives that way in demo/.

RECCO_NOW ("YYYY-MM-DD" or "YYYY-MM-DDTHH:MM:SS") freezes the clock for the dates
recco stamps on what it writes, so a build can be repeated byte for byte.
"""
import datetime
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def home():
    """The folder named by RECCO_HOME, or None for the repository's own folders."""
    value = os.environ.get("RECCO_HOME", "").strip()
    return pathlib.Path(value).expanduser().resolve() if value else None


HOME = home()
DATA = HOME / "data" if HOME else ROOT / "data"
WEB_DATA = HOME / "web-data" if HOME else ROOT / "web" / "data"


def now():
    """The time to stamp on what is written: RECCO_NOW when set, else the clock."""
    value = os.environ.get("RECCO_NOW", "").strip()
    if not value:
        return datetime.datetime.now().replace(microsecond=0)
    if len(value) == 10:
        return datetime.datetime.combine(datetime.date.fromisoformat(value), datetime.time(12))
    return datetime.datetime.fromisoformat(value).replace(microsecond=0)


def today():
    return now().date()


def frozen():
    """True when RECCO_NOW holds the clock still."""
    return bool(os.environ.get("RECCO_NOW", "").strip())
