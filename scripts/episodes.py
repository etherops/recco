"""Keep the number of episodes in each season of the watched series, so the app can tell a
series that was left part-way from one that was watched to the end.

    python3 scripts/episodes.py              # at most 400 requests
    python3 scripts/episodes.py --limit 60

Reads the series in data/history.json that were matched to a catalog title and asks JustWatch
(jw.episode_counts) for their seasons, one request a second. Writes data/episodes.json:
{title id: {"at": "YYYY-MM-DD", "seasons": {"1": 10, "2": 8}}}. Series never asked come first,
then the ones asked more than STALE days ago that were played within the past year, oldest
check first. A series for which nothing comes back is kept with empty seasons, so it is not
asked again for STALE days. The file is saved after every answer, and a refusal (HTTP 403 or
429) ends the run with what was saved.
"""
import argparse
import datetime
import json
import pathlib
import sys
import time
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import jw  # noqa: E402
import paths  # noqa: E402

HISTORY = paths.DATA / "history.json"
OUT = paths.DATA / "episodes.json"
STALE = 30    # days before a series is asked again
RECENT = 365  # only series played within this many days are asked again
PAUSE = 1.0   # seconds between requests


def load():
    return json.loads(OUT.read_text()) if OUT.exists() else {}


def save(cache):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, indent=0, sort_keys=True))
    tmp.replace(OUT)


def series(records):
    """{title id: last play day} for the series matched to a catalog title."""
    out = {}
    for r in records:
        tid = (r.get("meta") or {}).get("id")
        if r.get("type") == "tv" and tid:
            out[tid] = max(out.get(tid, ""), r.get("last") or "")
    return out


def due(records, cache, today=None):
    """Title ids to ask, in order: never asked first (in history order), then stale ones that
    were played within RECENT days, the oldest check first."""
    today = today or paths.today()
    stale_before = (today - datetime.timedelta(days=STALE)).isoformat()
    recent_after = (today - datetime.timedelta(days=RECENT)).isoformat()
    shows = series(records)
    missing = [t for t in shows if t not in cache]
    stale = sorted((t for t in shows if t in cache and (cache[t].get("at") or "") < stale_before
                    and shows[t] >= recent_after), key=lambda t: (cache[t].get("at") or "", t))
    return missing + stale


def update(limit, fetch=None):
    """Send at most `limit` requests, a retry counting as one, a series at a time. A series whose
    answer did not arrive within the limit is asked again next time. Returns
    {"fetched", "found", "empty", "error"}."""
    fetch = fetch or jw.episode_counts
    records = json.loads(HISTORY.read_text()) if HISTORY.exists() else []
    cache = load()
    result = {"fetched": 0, "found": 0, "empty": 0, "error": None}
    outer, cap = jw.CEILING, jw.REQUESTS + max(limit, 0)
    jw.CEILING = cap if outer is None else min(outer, cap)
    try:
        for n, tid in enumerate(due(records, cache)[:max(limit, 0)]):
            if n:
                time.sleep(PAUSE)
            try:
                counts = fetch(tid)
            except urllib.error.HTTPError as e:
                result["error"] = f"episode lookup refused (HTTP {e.code}); stopped after {n}"
                break
            except jw.OverBudget as e:
                if outer is not None and jw.REQUESTS >= outer:   # someone else's ceiling, not this run's limit
                    result["error"] = str(e)
                break
            except (OSError, RuntimeError) as e:  # offline, network trouble, or an error answer
                result["error"] = f"episode lookup failed ({e}); stopped after {n}"
                break
            cache[tid] = {"at": paths.today().isoformat(),
                          "seasons": {str(k): v for k, v in sorted(counts.items())}}
            save(cache)
            result["fetched"] += 1
            result["found" if counts else "empty"] += 1
    finally:
        jw.CEILING = outer
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=400, help="most requests to send (default 400)")
    args = ap.parse_args(argv)
    r = update(args.limit)
    print(f"{r['fetched']} series asked: {r['found']} with episode counts, {r['empty']} empty, "
          f"{len(load())} on file -> {OUT}" + (f"; {r['error']}" if r["error"] else ""))
    return 1 if r["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
