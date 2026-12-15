"""Download streaming catalogs (US) into data/catalog.json.

    python3 scripts/fetch_catalog.py            # every library: the services, the stores, the channels
    python3 scripts/fetch_catalog.py nfx hlu    # just these, merged into what is on disk

A library is a service in jw.SERVICES (what the subscription includes), a store
in jw.STORES (rent or buy, which costs extra), or a channel in jw.CHANNELS (an
add-on subscription sold inside a service, such as a Prime Video channel). A
service or a channel is downloaded whole. A store is far too big for that, so it
is the most popular titles of each release-year bucket.

A channel is usually small: it is paged whole in one query when it holds no more
than the 1,900 the source pages to, by type when a type fits, and by release-year
bucket otherwise.

JustWatch stops paging at 1,900 titles a query, so every library is pulled in
release-year buckets per type, most popular first. The file is saved after every
library, so a refused or interrupted run keeps what it already has. Requests are
paced; the source blocks heavy use.

A title that a run no longer finds in a library is retired from it, and a title
left in no library at all is dropped.
"""
import json
import pathlib
import sys
import time
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import jw  # noqa: E402
import paths  # noqa: E402

OUT = paths.DATA / "catalog.json"
PAGE_LIMIT = 1900   # the source returns nothing past this offset
STORE_BUCKET = 700  # a store is sampled: this many per bucket and type
PAUSE = 1.0         # seconds between requests
SHRINK = 0.6        # a library that comes back smaller than this share of last time is not believed
BUCKETS = [
    (1900, 1969), (1970, 1979), (1980, 1989), (1990, 1999), (2000, 2004),
    (2005, 2009), (2010, 2013), (2014, 2016), (2017, 2018), (2019, 2020),
    (2021, 2022), (2023, 2023), (2024, 2024), (2025, 2025), (2026, 2027),
]
LIBRARIES = list(jw.SERVICES) + list(jw.STORES) + list(jw.CHANNELS)


class FetchError(Exception):
    """A library could not be downloaded; what was on disk for it is unchanged."""


def library_name(code):
    if code in jw.CHANNELS:
        c = jw.CHANNELS[code]
        return f"{c['name']} channel on {jw.SERVICES[c['parent']]}"
    return jw.SERVICES[code] if code in jw.SERVICES else jw.SERVICES[jw.STORES[code]] + " store"


def channel_codes(t):
    """The codes of every channel a catalog record is on."""
    return {e["code"] for entries in (t.get("channels") or {}).values() for e in entries}


def in_library(t, code):
    """Is this catalog record in the library? Included for a service, rent or buy for a store,
    carried for a channel."""
    if code in jw.STORES:
        return jw.STORES[code] in (t.get("extra") or {})
    if code in jw.CHANNELS:
        return code in channel_codes(t)
    return code in (t.get("services") or {})


def libraries_of(t):
    """Every library code a catalog record is in (in_library for all codes at once)."""
    out = set(t.get("services") or {})
    out |= {store for store, service in jw.STORES.items() if service in (t.get("extra") or {})}
    return out | channel_codes(t)


def drop_channels(channels, codes):
    """A record's channels without the given channel codes; a service left with none is dropped."""
    out = {}
    for parent, entries in (channels or {}).items():
        kept = [e for e in entries if e["code"] not in codes]
        if kept:
            out[parent] = kept
    return out


def merge(titles, fresh, codes):
    """Fold one run's downloads into the catalog.

    A freshly downloaded record replaces the old one: it lists every offer the
    title has. A title this run did not see is no longer in the libraries this
    run fetched, so it is retired from them and keeps the rest. A title left
    with no offer at all is dropped.
    """
    services = {c for c in codes if c in jw.SERVICES}
    stores = {jw.STORES[c] for c in codes if c in jw.STORES}
    channels = {c for c in codes if c in jw.CHANNELS}
    out = {}
    for t in titles:
        if t["id"] not in fresh:
            t = dict(t, services={c: u for c, u in (t.get("services") or {}).items() if c not in services},
                     extra={c: d for c, d in (t.get("extra") or {}).items() if c not in stores},
                     channels=drop_channels(t.get("channels"), channels))
            if not t["services"] and not t["extra"] and not t["channels"]:
                continue
        out[t["id"]] = t
    out.update(fresh)
    return list(out.values())


def page_through(flt, found, limit=PAGE_LIMIT, give_up_over=None):
    """Page one query into `found` ({id: record}) until `limit` titles or the end.

    With give_up_over, stops after the first page when the query holds more titles than
    that (what the first page brought is kept). Returns (titles paged, total the query holds)."""
    after, got, total = "", 0, 0
    while got < limit:
        page = jw.popular(flt, after=after)
        total = page["totalCount"]
        for e in page["edges"]:
            rec = jw.slim(e["node"])
            if rec["title"]:
                found[rec["id"]] = rec
        got += len(page["edges"])
        time.sleep(PAUSE)
        if give_up_over is not None and total > give_up_over:
            break
        if not page["pageInfo"]["hasNextPage"] or not page["edges"]:
            break
        after = page["pageInfo"]["endCursor"]
    return got, total


def fetch_channel(code):
    """Every title on a channel, as {id: record}: whole when it fits under the paging limit,
    else by type, else by type and release-year bucket."""
    found = {}
    base = {"packages": [code], "monetizationTypes": ["FLATRATE"]}
    got, total = page_through(base, found, give_up_over=PAGE_LIMIT)
    if total <= PAGE_LIMIT:
        print(f"{library_name(code)}: {got} of {total}", flush=True)
        return found
    for otype in ("MOVIE", "SHOW"):
        got, total = page_through(dict(base, objectTypes=[otype]), found, give_up_over=PAGE_LIMIT)
        if total > PAGE_LIMIT:
            for lo, hi in BUCKETS:
                page_through(dict(base, objectTypes=[otype], releaseYear={"min": lo, "max": hi}), found)
        print(f"{library_name(code)} {otype}: {total} ({len(found)} so far)", flush=True)
    return found


def fetch_service(code):
    """Every title JustWatch lists in this library, as {id: record}."""
    if code in jw.CHANNELS:
        return fetch_channel(code)
    store = code in jw.STORES
    limit = STORE_BUCKET if store else PAGE_LIMIT
    found = {}
    for otype in ("MOVIE", "SHOW"):
        for lo, hi in BUCKETS:
            after, got = "", 0
            while got < limit:
                page = jw.popular({
                    "packages": [code], "monetizationTypes": ["RENT", "BUY"] if store else ["FLATRATE"],
                    "objectTypes": [otype], "releaseYear": {"min": lo, "max": hi},
                }, after=after)
                for e in page["edges"]:
                    rec = jw.slim(e["node"])
                    if rec["title"]:
                        found[rec["id"]] = rec
                got += len(page["edges"])
                time.sleep(PAUSE)
                if not page["pageInfo"]["hasNextPage"] or not page["edges"]:
                    break
                after = page["pageInfo"]["endCursor"]
            print(f"{library_name(code)} {otype} {lo}-{hi}: {got} of {page['totalCount']} ({len(found)} so far)", flush=True)
    return found


def save(cat):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cat))


def runs_path():
    return OUT.parent / "catalog-runs.json"


def runs():
    """{library code: {at, titles, added, retired}}: the last download of each library, for the Import page."""
    path = runs_path()
    return json.loads(path.read_text()) if path.exists() else {}


def record_run(code, before, after):
    """Note one finished download: when, how many titles the library holds now, and how many came and went."""
    log = runs()
    log[code] = {"at": paths.now().isoformat(), "titles": len(after),
                 "added": len(after - before), "retired": len(before - after)}
    runs_path().write_text(json.dumps(log, indent=1))


def channels_key(parent):
    """The catalog-runs entry that counts the titles on any of a service's channels."""
    return f"{parent}:channels"


def record_channels(parent, titles):
    """Note how many titles are on any channel sold inside `parent`, after one of its channels
    was downloaded (the Import page sums the channels' own runs and shows this as the total)."""
    log = runs()
    log[channels_key(parent)] = {"at": paths.now().isoformat(),
                                 "titles": sum(1 for t in titles if (t.get("channels") or {}).get(parent))}
    runs_path().write_text(json.dumps(log, indent=1))


def library_ids(titles, code):
    return {t["id"] for t in titles if in_library(t, code)}


def main(codes):
    """Download the libraries in order and save after each. Returns the codes finished.

    Raises FetchError at the first library that cannot be downloaded or that
    comes back implausibly small; the libraries finished before it stay saved.
    """
    unknown = [c for c in codes if c not in LIBRARIES]
    if unknown:
        raise FetchError(f"unknown library code(s) {unknown}; known: {', '.join(LIBRARIES)}")
    cat = json.loads(OUT.read_text()) if OUT.exists() else {"titles": [], "fetched": {}}
    cat["source"] = "JustWatch, US"
    fresh, done = {}, []
    for code in codes:
        name = library_name(code)
        before = library_ids(cat["titles"], code)
        had = len(before)
        try:
            found = fetch_service(code)
        except urllib.error.HTTPError as e:
            raise FetchError(f"{name}: the source refused the request (HTTP {e.code}). Kept what was already on disk; "
                             f"libraries finished this run: {done or 'none'}. Try again later.")
        except (OSError, RuntimeError) as e:  # offline, a timeout, or an error in the answer
            raise FetchError(f"{name}: the download failed ({e}). Kept what was already on disk; "
                             f"libraries finished this run: {done or 'none'}.")
        got = sum(1 for t in found.values() if in_library(t, code))
        if not got:
            raise FetchError(f"{name}: nothing came back for code {code!r}; check jw.SERVICES, jw.STORES and jw.CHANNELS. "
                             "Nothing changed for it.")
        if got < had * SHRINK:
            raise FetchError(f"{name}: only {got} titles came back where there were {had}; not believed, nothing retired. "
                             f"Libraries finished this run: {done or 'none'}.")
        fresh.update(found)
        done.append(code)
        cat["titles"] = merge(cat["titles"], fresh, done)
        cat["fetched"][code] = paths.today().isoformat()
        save(cat)
        record_run(code, before, library_ids(cat["titles"], code))
        if code in jw.CHANNELS:
            record_channels(jw.CHANNELS[code]["parent"], cat["titles"])
        now = sum(1 for t in cat["titles"] if in_library(t, code))
        print(f"{name}: {now} titles; catalog now {len(cat['titles'])}", flush=True)
    return done


if __name__ == "__main__":
    try:
        main(sys.argv[1:] or LIBRARIES)
    except FetchError as e:
        sys.exit(str(e))
