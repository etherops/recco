"""Parse the watch history into one record per title.

The history is the legacy Prime export (data/watch-history-export.csv, counted
as "amp") plus one file per service under data/history/<code>.csv, written by
scripts/imports.py. All have no header; columns are date, "Series" | "Movie",
title, episode. Series titles carry season suffixes ("Hollowmere Season 3",
"Night Orchard: The Complete Fifth Season") that are folded into one show here.
"""
import csv
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import paths  # noqa: E402

EXPORT = paths.DATA / "watch-history-export.csv"
HISTORY_DIR = paths.DATA / "history"

_ORD = "first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|final"
_NUM = r"\d+|one|two|three|four|five|six|seven|eight|nine|ten"
_WORDNUM = {w: i + 1 for i, w in enumerate(
    "one two three four five six seven eight nine ten".split())}
_ORDNUM = {w: i + 1 for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth".split())}

_PAREN = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_SEASON = re.compile(
    rf"[\s,:\-–—]*\b(?:the\s+)?(?:complete\s+)?(?:"
    rf"(?:season|series|book|volume|vol\.?|chapter)\s+(?P<n>{_NUM})"
    rf"|(?P<o>{_ORD})\s+season"
    rf"|complete\s+series|the\s+complete\s+collection"
    rf"|s(?P<s>\d{{1,2}})(?=$|\s*:)"
    rf")\b.*$",
    re.I,
)


def split_season(title):
    """'Hollowmere Season 3' -> ('Hollowmere', 3); a title with no season -> (title, None)."""
    t = _PAREN.sub("", title).strip()
    t = re.sub(r"^masterpiece:\s*", "", t, flags=re.I)
    t = re.sub(r"\s+(19|20)\d\d$", "", t)  # "Mr. Pennywhistle's Workshop 1999"
    m = _SEASON.search(t)
    if not m or m.start() == 0:
        return _unflip(t), None
    n = m.group("n") or m.group("s")
    o = m.group("o")
    season = None
    if n:
        season = int(n) if n.isdigit() else _WORDNUM.get(n.lower())
    elif o:
        season = _ORDNUM.get(o.lower())
    return _unflip(t[: m.start()].strip(" ,:-–—")), season


def _unflip(name):
    """'TOWER OF GLASS, THE' -> 'The TOWER OF GLASS'."""
    return re.sub(r"^(.*), the$", r"The \1", name, flags=re.I)


def norm(title):
    """Loose key for comparing titles across sources."""
    t = _PAREN.sub("", title or "").lower().replace("&", "and")
    t = re.sub(r"[’'`]", "", t)
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return re.sub(r"^(the|a|an) ", "", t)


def read_rows(path):
    """The set of (date, kind, title, episode) rows in one headerless history file."""
    if not path.exists():
        return set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {tuple(r[:4]) for r in csv.reader(f) if len(r) >= 4}  # exports repeat rows


def rows_by_source():
    """{service code: set of rows} for every history on file."""
    out = {}
    if EXPORT.exists():
        out["amp"] = read_rows(EXPORT)
    if HISTORY_DIR.is_dir():
        for path in sorted(HISTORY_DIR.glob("*.csv")):
            out.setdefault(path.stem, set()).update(read_rows(path))
    return out


def fold(kind, title):
    """(key, type, name, season) for one row, or None for a clip that is not a title."""
    if kind == "Movie":
        # Trailers and bonus clips are exported as "movies" named like episodes.
        if re.match(r"(episode|ep\.?)\s*\d+", title, re.I) or re.search(r"\btrailer\b", title, re.I):
            return None
        name, season, typ = _PAREN.sub("", title).strip(), None, "movie"
    else:
        name, season = split_season(title)
        typ = "tv"
    if not name:
        return None
    return f"{typ}:{norm(name)}", typ, name, season


def load():
    """Return {key: record} with one record per watched show or movie."""
    rows = {}
    for code, found in rows_by_source().items():
        for row in found:
            rows.setdefault(row, set()).add(code)
    out = {}
    for row in sorted(rows):
        date, kind, title, episode = row
        folded = fold(kind, title)
        if not folded:
            continue
        key, typ, name, season = folded
        rec = out.setdefault(key, {
            "key": key, "type": typ, "name": name, "first": date, "last": date,
            "plays": 0, "episodes": set(), "seasons": set(), "years": {}, "sources": set(),
        })
        rec["first"] = min(rec["first"], date)
        rec["last"] = max(rec["last"], date)
        rec["plays"] += 1
        rec["years"][date[:4]] = rec["years"].get(date[:4], 0) + 1
        rec["sources"] |= rows[row]
        if typ == "tv":
            rec["episodes"].add((season, episode))
            if season:
                rec["seasons"].add(season)
    for rec in out.values():
        rec["episodes"] = len(rec["episodes"])
        rec["seasons"] = sorted(rec["seasons"])
        rec["sources"] = sorted(rec["sources"])
    return out


if __name__ == "__main__":
    h = load()
    tv = sorted((r for r in h.values() if r["type"] == "tv"), key=lambda r: -r["episodes"])
    mv = sorted((r for r in h.values() if r["type"] == "movie"), key=lambda r: r["last"], reverse=True)
    print(len(tv), "shows,", len(mv), "movies")
    for r in tv:
        print(f"{r['episodes']:4d} {r['first'][:4]}-{r['last'][:4]} s{r['seasons']} {r['name']}")
    for r in mv:
        print(f"     {r['last']} {r['name']}")
