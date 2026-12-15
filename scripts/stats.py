"""Write what the Stats page charts: every watched title with the day of each play.

    python3 scripts/stats.py        # also run by recommend.py

Reads the plays through history.py, the identified titles in data/history.json and the
episode counts in data/episodes.json (scripts/episodes.py).
Writes web/data/stats.json: {"built", "titles": [{key, title, type, genres, year,
released, runtime, rating, imdb, cast, poster, plays: {service code: [[day, episode]]}}]}.
A series also carries "seasons" (how many seasons the catalog lists) and "eps" ({season
number as text: episodes in it}, specials left out) when they are known; both are left out
when not.
The page does the counting (web/stats.js), so it can count any stretch of time.
"""
import collections
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import history  # noqa: E402
import paths  # noqa: E402

HISTORY = paths.DATA / "history.json"
EPISODES = paths.DATA / "episodes.json"
OUT = paths.WEB_DATA / "stats.json"
PLACEHOLDERS = {"unknown title name"}  # what Prime's history shows for a title it no longer has a name for


def episode_label(season, episode):
    """A short name for one episode, the same every time it is played: "S2 E9 The Guide"."""
    m = re.match(r"(?:episode|ep\.?)\s*(\d+)\s*[:\-]?\s*(.*)", episode, re.I)
    if m:
        name = m.group(2).strip()
        if re.search(r"(?:episode|ep\.?)\s*\d+$", name, re.I):  # "Episode 1: Episode 1", "Corniche Ep. 4"
            name = ""
        episode = "E" + m.group(1) + (" " + name if name else "")
    return " ".join(x for x in (f"S{season}" if season else "", episode.strip()) if x)


def plays_by_title(rows_by_source):
    """{title key: {service code: [[day, episode]]}}, oldest first, one pair per play ("" for a film);
    clips that are not titles are left out."""
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    for code, rows in rows_by_source.items():
        for date, kind, title, episode in sorted(rows):
            f = history.fold(kind, title)
            if f:
                out[f[0]][code].append([date, episode_label(f[3], episode) if f[1] == "tv" else ""])
    return out


def build(records, rows_by_source, episodes=None):
    """One entry per watched title, most played first. `records` are history.json's, `episodes`
    is episodes.json's ({title id: {"at", "seasons": {season: count}}})."""
    plays = plays_by_title(rows_by_source)
    episodes = episodes or {}
    titles = []
    for r in records:
        days = plays.get(r["key"])
        if not days or r["name"].lower() in PLACEHOLDERS:
            continue
        m = r.get("meta") or {}
        titles.append({
            "key": r["key"], "title": m.get("title") or r["name"], "type": r["type"],
            "genres": [g for g in m.get("genres", []) if g != "eur"], "year": m.get("year"),
            "released": m.get("released"), "runtime": m.get("runtime"), "rating": m.get("rating") or None,
            "imdb": m.get("imdb"), "cast": (m.get("cast") or [])[:6], "poster": m.get("poster"),
            "plays": dict(days),
        })
        if r["type"] == "tv":
            if m.get("seasons"):
                titles[-1]["seasons"] = m["seasons"]
            eps = (episodes.get(m.get("id")) or {}).get("seasons") if m.get("id") else None
            if eps:
                titles[-1]["eps"] = dict(eps)
    titles.sort(key=lambda t: -sum(len(d) for d in t["plays"].values()))
    out = {"built": paths.today().isoformat(), "titles": titles}
    if paths.frozen():  # a household built for one fixed day (the demo): the page counts back from that day
        out["today"] = out["built"]
    return out


def write():
    records = json.loads(HISTORY.read_text()) if HISTORY.exists() else []
    episodes = json.loads(EPISODES.read_text()) if EPISODES.exists() else {}
    data = build(records, history.rows_by_source(), episodes)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    return data


if __name__ == "__main__":
    d = write()
    print(f"{len(d['titles'])} titles, {sum(len(x) for t in d['titles'] for x in t['plays'].values())} plays -> {OUT}")
