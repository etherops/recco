"""Identify each watched title so the history has genres, cast, ratings and
scores. Writes data/history.json.

    python3 scripts/enrich_history.py

A title is first looked for in the local catalog (data/catalog.json: same type,
same name), which costs no request. Only the rest are searched on JustWatch,
one at a time, paced, at most MAX_LOOKUPS a run; a refusal from the source ends
the searching for this run and the next run carries on. Searches are cached in
data/history_lookup.json (None there means "searched, nothing found").
"""
import difflib
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import fetch_catalog  # noqa: E402
import history  # noqa: E402
import jw  # noqa: E402
import paths  # noqa: E402

CACHE = paths.DATA / "history_lookup.json"
OUT = paths.DATA / "history.json"
CATALOG = paths.DATA / "catalog.json"
MAX_LOOKUPS = 400  # JustWatch searches a run
SAVE_EVERY = 50


def best_match(name, typ, candidates):
    """Pick the search result that is the watched title, or None."""
    want = history.norm(name)
    scored = []
    for c in candidates:
        if c["type"] != typ or not c["title"]:
            continue
        got = history.norm(c["title"])
        if got == want:
            sim = 1.0
        else:
            sim = difflib.SequenceMatcher(None, want, got).ratio()
            # "Harlan's 9" vs "Harlan's Nine", subtitle variants, etc.
            if want and (got.startswith(want + " ") or want.startswith(got + " ")) and min(len(want), len(got)) >= 8:
                sim = max(sim, 0.9)
        if sim >= 0.88:
            scored.append((round(sim, 2), c.get("votes") or 0, c))
    if not scored:
        return None
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return scored[0][2]


def lookup(rec):
    page = jw.popular(
        {"searchQuery": rec["name"], "objectTypes": ["MOVIE" if rec["type"] == "movie" else "SHOW"]},
        first=6,
    )
    return best_match(rec["name"], rec["type"], [jw.slim(e["node"]) for e in page["edges"]])


def load_catalog():
    """The catalog's title records, or [] when it has not been downloaded."""
    return json.loads(CATALOG.read_text())["titles"] if CATALOG.exists() else []


def catalog_index(titles):
    """{(type, normalised title): record}, the most-voted record when names collide."""
    out = {}
    for t in titles:
        k = (t.get("type"), history.norm(t.get("title")))
        if k[1] and (k not in out or (t.get("votes") or 0) > (out[k].get("votes") or 0)):
            out[k] = t
    return out


def run(log=print):
    """Identify the history, write data/history.json and return the counts."""
    hist = history.load()
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    local = catalog_index(load_catalog())
    meta = {}
    for key, rec in hist.items():
        meta[key] = local.get((rec["type"], history.norm(rec["name"]))) or cache.get(key)
    todo = sorted((r for k, r in hist.items() if not meta[k] and k not in cache),
                  key=lambda r: r["last"], reverse=True)
    log(f"{len(hist)} watched titles, {len(todo)} to look up")

    looked = 0
    for rec in todo[:MAX_LOOKUPS]:
        if looked:
            time.sleep(fetch_catalog.PAUSE)
        looked += 1
        try:
            match = lookup(rec)
        except OSError as e:  # refused (HTTPError) or offline: stop, retry these next run
            log(f"lookups stopped: {e}")
            break
        except Exception as e:  # an odd answer for one title: skip it, uncached
            log(f"lookup failed for {rec['name']}: {e}")
            continue
        cache[rec["key"]] = meta[rec["key"]] = match
        if looked % SAVE_EVERY == 0:
            CACHE.write_text(json.dumps(cache))
            log(f"looked up {looked} of {len(todo)}")
    if looked:
        CACHE.write_text(json.dumps(cache))

    out = [{**rec, "meta": meta[key]} for key, rec in hist.items()]
    OUT.write_text(json.dumps(out))
    unmatched = sorted((r for r in out if not r["meta"]), key=lambda r: r["last"], reverse=True)
    return {"watched": len(out), "matched": len(out) - len(unmatched), "looked_up": looked,
            "unmatched": [r["name"] for r in unmatched]}


def main():
    res = run(lambda *words: print(*words, flush=True))
    print(f"matched {res['matched']} of {res['watched']} ({res['looked_up']} looked up); wrote {OUT}")


if __name__ == "__main__":
    main()
