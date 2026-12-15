"""Refresh the streaming catalogs and rebuild the app data, for a scheduled run.

    python3 scripts/refresh.py            # every library
    python3 scripts/refresh.py nfx amz    # just these

Downloads the libraries through fetch_catalog (the add-on channels in turns: see
CHANNEL_BUDGET), puts back hand-picked titles that
fell out of a store's popularity sample but are still offered, asks for the
episode counts of up to EPISODE_BUDGET watched series (scripts/episodes.py), rebuilds
web/data/recs.json, and records what changed: data/refresh.json describes the
last run, data/refresh.log gets one line per run. Exits 1 if any library did
not finish; the ones finished before it are kept.
"""
import contextlib
import json
import os
import sys
import time
import urllib.error

import episodes
import fetch_catalog
import jw
import paths
import recommend

DATA = recommend.DATA
STYLES = DATA / "styles.json"
LOCK = DATA / "refresh.lock"
REPORT = DATA / "refresh.json"
LOG = DATA / "refresh.log"
RESCUE_CAP = 60  # title lookups a run
SHOW = 40        # titles listed per library in the report
# Requests a run may spend on the add-on channels. There are over a hundred of them, too many
# for one run under the source's limits, so a run takes the channels checked longest ago first
# and leaves the rest, listed under "channels_waiting", for the next run.
CHANNEL_BUDGET = 300
# Requests a run may spend on episode counts for the watched series (see episodes.py).
EPISODE_BUDGET = 60


class Locked(Exception):
    """Another refresh is running."""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextlib.contextmanager
def lock(path):
    """Hold a pid lock file; a lock left by a dead process is taken over."""
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                pid = int(path.read_text().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid and pid != os.getpid() and alive(pid):
                raise Locked(f"another refresh is running (pid {pid}, lock {path})")
            path.unlink()
    with os.fdopen(fd, "w") as f:
        f.write(str(os.getpid()))
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


def load_titles():
    return recommend.load_json(fetch_catalog.OUT, {"titles": []})["titles"]


def label(t):
    return f"{t.get('title')} ({t.get('year')})" if t.get("year") else str(t.get("title"))


def snapshot(titles, codes):
    """{code: {id: label}} of what each library holds."""
    out = {c: {} for c in codes}
    for t in titles:
        for c in fetch_catalog.libraries_of(t) & out.keys():
            out[c][t["id"]] = label(t)
    return out


def diff(before, after_titles, code):
    """What one library gained and lost. `before` is {id: label} from snapshot()."""
    after = snapshot(after_titles, [code])[code]
    added = sorted(after[i] for i in after.keys() - before.keys())
    retired = sorted(before[i] for i in before.keys() - after.keys())
    return {"name": fetch_catalog.library_name(code), "before": len(before), "after": len(after),
            "added": len(added), "retired": len(retired),
            "added_titles": added[:SHOW], "retired_titles": retired[:SHOW]}


def offered(t):
    """Can the title still be watched: included, for rent or sale, or on a channel."""
    return bool(t and (t.get("services") or t.get("extra") or t.get("channels")))


def picks_to_rescue(styles, titles):
    """Ids of hand-picked titles that the catalog no longer offers anywhere."""
    by_id = {t["id"]: t for t in titles}
    out = []
    for s in styles:
        for p in s.get("picks", []):
            tid = p.get("id")
            if tid and tid not in out and not offered(by_id.get(tid)):
                out.append(tid)
    return out


def rescue(ids, lookup=None):
    """Look each id up directly. Returns (records still offered, error text or None)."""
    lookup = lookup or jw.title
    found, error = [], None
    for n, tid in enumerate(ids[:RESCUE_CAP]):
        if n:
            time.sleep(fetch_catalog.PAUSE)
        try:
            rec = lookup(tid)
        except urllib.error.HTTPError as e:
            error = f"pick lookup refused (HTTP {e.code}); stopped after {n} of {len(ids)}"
            break
        except (OSError, RuntimeError) as e:  # offline, or the source answered with an error
            error = f"pick lookup failed ({e}); stopped after {n} of {len(ids)}"
            break
        if offered(rec):
            found.append(rec)
    return found, error


def restore(records):
    """Put rescued records into the catalog on disk."""
    if not records:
        return
    cat = recommend.load_json(fetch_catalog.OUT, {"titles": [], "fetched": {}})
    fresh = {r["id"]: r for r in records}
    cat["titles"] = [t for t in cat["titles"] if t["id"] not in fresh] + list(fresh.values())
    fetch_catalog.save(cat)


def update_episodes():
    """Ask for episode counts within EPISODE_BUDGET. Returns (series fetched, error text or None);
    a failure is reported, never raised, so the rebuild still runs."""
    try:
        r = episodes.update(EPISODE_BUDGET)
    except Exception as e:  # a broken cache file or anything else: report it and go on
        return 0, f"episode counts failed ({e})"
    return r["fetched"], r["error"]


def now():
    return paths.now().isoformat(timespec="seconds")


def summary_line(report):
    parts = [report["finished"]]
    for code, d in report["libraries"].items():
        parts.append(f"{code} +{d['added']}/-{d['retired']}")
    if report["picks_rescued"]:
        parts.append(f"rescued {len(report['picks_rescued'])}")
    if report["picks_gone"]:
        parts.append(f"picks gone {len(report['picks_gone'])}")
    if report.get("episodes"):
        parts.append(f"episodes {report['episodes']}")
    if report.get("channels_waiting"):
        parts.append(f"channels waiting {len(report['channels_waiting'])}")
    if not report.get("rebuilt"):
        parts.append("app data not rebuilt")
    if report["error"]:
        parts.append(f"error: {report['error']}")
    return " ".join(parts)


def rebuild():
    """Run recommend.main(); returns an error text or None."""
    try:
        recommend.main()
    except SystemExit as e:
        if e.code not in (None, 0):
            return f"rebuild failed: {e.code}"
    return None


def default_codes():
    """Every library: the services, the stores, then the channels checked longest ago first
    (never checked first, in jw.CHANNELS order)."""
    last = fetch_catalog.runs()
    channels = sorted(jw.CHANNELS, key=lambda c: (last.get(c) or {}).get("at") or "")
    return list(jw.SERVICES) + list(jw.STORES) + channels


def fetch(codes):
    """Download the libraries one at a time, stopping at the first failure. The channels together
    never take more than CHANNEL_BUDGET requests in a run: one that would not fit, going by its
    size at the last check, is not started, and one that runs into the limit part-way is cut off
    there with nothing of it kept. Both wait for the next run.

    Returns (codes finished, error text or None, channel codes left waiting)."""
    done, waiting, spent_from, last = [], [], None, fetch_catalog.runs()
    for code in codes:
        channel = code in jw.CHANNELS
        if channel:
            if spent_from is None:
                spent_from = jw.REQUESTS
            left = CHANNEL_BUDGET - (jw.REQUESTS - spent_from)
            known = (last.get(code) or {}).get("titles")
            need = 1 if known is None else known // jw.PAGE + 1
            if left < need:
                waiting.append(code)
                continue
            jw.CEILING = spent_from + CHANNEL_BUDGET
        try:
            done += fetch_catalog.main([code])
        except jw.OverBudget:
            waiting.append(code)
        except fetch_catalog.FetchError as e:
            return done, str(e), waiting
        finally:
            if channel:
                jw.CEILING = None
    return done, None, waiting


def refresh(codes):
    """One refresh run. Returns the report."""
    report = {"started": now(), "finished": None, "ok": False, "error": None, "libraries": {},
              "picks_rescued": [], "picks_gone": [], "rebuilt": False, "channels_waiting": [],
              "episodes": 0}
    errors = []
    unknown = [c for c in codes if c not in fetch_catalog.LIBRARIES]
    if unknown:
        report["error"] = f"unknown library code(s) {unknown}; known: {', '.join(fetch_catalog.LIBRARIES)}"
        report["finished"] = now()
        return report

    before = snapshot(load_titles(), codes)
    done, err, waiting = fetch(codes)
    errors += [err] if err else []
    report["channels_waiting"] = waiting

    styles = recommend.load_json(STYLES, [])
    rescued, err = rescue(picks_to_rescue(styles, load_titles()))
    errors += [err] if err else []
    restore(rescued)
    report["picks_rescued"] = [label(r) for r in rescued]

    report["episodes"], err = update_episodes()
    errors += [err] if err else []

    titles = load_titles()
    report["libraries"] = {c: diff(before[c], titles, c) for c in done}
    report["picks_gone"] = recommend.build_styles(styles, titles)[1]

    if done or rescued or report["episodes"]:
        err = rebuild()
        errors += [err] if err else []
        report["rebuilt"] = not err
    report["ok"] = not errors and done == [c for c in codes if c not in waiting]
    report["error"] = "; ".join(errors) or None
    report["finished"] = now()
    return report


def write(report):
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=1))
    with LOG.open("a") as f:
        f.write(summary_line(report) + "\n")


def main(codes):
    """Refresh under the lock, record the run, and return the exit status."""
    codes = list(codes) or default_codes()
    try:
        with lock(LOCK):
            report = refresh(codes)
            write(report)
    except Locked as e:
        print(e, file=sys.stderr)
        return 1
    print(summary_line(report))
    waiting = set(report.get("channels_waiting") or [])
    return 0 if all(c in report["libraries"] or c in waiting for c in codes) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
