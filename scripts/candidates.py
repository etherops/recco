"""List unwatched titles on the streaming services for the recommender (the agent) to choose from.

This only enumerates what is available; the choosing is done by reading the list.

    python3 scripts/candidates.py --genre fnt --not-genre ani --min-votes 3000
    python3 scripts/candidates.py --kw "sword" monastery --person "Mara Holloway"
    python3 scripts/candidates.py --genre scf --service nfx hlu --not-service amp
    python3 scripts/candidates.py --genre wsn --extra      # rent or buy only, included nowhere
    python3 scripts/candidates.py --genre crm --channels   # on an add-on channel, included nowhere
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import paths  # noqa: E402
import recommend  # noqa: E402

DATA = paths.DATA


def find(genre=(), not_genre=(), typ=None, min_votes=0, min_imdb=0, kw=(), person=(), any_genre=(),
         service=(), not_service=(), extra=False, channels=False):
    """Unwatched titles. By default those a subscription includes; with `extra`, those that
    no subscription includes and that can only be rented or bought; with `channels`, those that
    no subscription includes and that an add-on channel carries (`service` then names the
    service that sells the channel)."""
    titles = json.loads((DATA / "catalog.json").read_text())["titles"]
    hist = json.loads((DATA / "history.json").read_text())
    feedback = recommend.load_json(DATA / "feedback.json", {})
    ids, names = recommend.seen_keys(hist, feedback)
    out = []
    for t in titles:
        if channels:
            where = t.get("channels") or {}
        else:
            where = t.get("extra", {}) if extra else t["services"]
        if not where or ((extra or channels) and t["services"]) or recommend.is_seen(t, ids, names):
            continue
        if service and not set(service) & set(where):
            continue
        if set(not_service) & set(t["services"]):
            continue
        if typ and t["type"] != typ:
            continue
        g = set(t["genres"])
        if any(x not in g for x in genre) or any(x in g for x in not_genre):
            continue
        if any_genre and not g & set(any_genre):
            continue
        if (t.get("votes") or 0) < min_votes or (t.get("imdb") or 0) < min_imdb:
            continue
        text = f"{t['title']} {t.get('desc') or ''}".lower()
        people = set(t["cast"] + t["directors"])
        if (kw or person) and not (any(k.lower() in text for k in kw) or any(p in people for p in person)):
            continue
        out.append(t)
    out.sort(key=lambda t: -(t.get("votes") or 0))
    return out


def where(t, extra=False, channels=False):
    """Where a listed title is: the services, the stores with the cheapest price, or the
    channels by name under the service that sells them ("amp:Starz/Shudder")."""
    if channels:
        return "+".join(f"{p}:" + "/".join(e["name"] for e in entries) for p, entries in t["channels"].items())
    if not extra:
        return "+".join(t["services"])
    return "+".join(f"{c}${min(v for k, v in d.items() if k != 'url')}" if len(d) > 1 else c for c, d in t["extra"].items())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--genre", nargs="*", default=[])
    ap.add_argument("--any-genre", nargs="*", default=[])
    ap.add_argument("--not-genre", nargs="*", default=[])
    ap.add_argument("--type", choices=["movie", "tv"])
    ap.add_argument("--min-votes", type=int, default=0)
    ap.add_argument("--min-imdb", type=float, default=0)
    ap.add_argument("--kw", nargs="*", default=[])
    ap.add_argument("--person", nargs="*", default=[])
    ap.add_argument("--service", nargs="*", default=[], help="on any of these (codes from jw.SERVICES)")
    ap.add_argument("--not-service", nargs="*", default=[], help="on none of these")
    ap.add_argument("--extra", action="store_true", help="rent or buy only: titles no subscription includes")
    ap.add_argument("--channels", action="store_true",
                    help="on an add-on channel only: titles no subscription includes")
    ap.add_argument("--limit", type=int, default=200)
    a = ap.parse_args()
    if a.extra and a.channels:
        ap.error("--extra and --channels are two different lists; pick one")
    rows = find(a.genre, a.not_genre, a.type, a.min_votes, a.min_imdb, a.kw, a.person, a.any_genre,
                a.service, a.not_service, a.extra, a.channels)[: a.limit]
    print(" | ".join(f"{t['title']} ({t['year']},{t['imdb']},{where(t, a.extra, a.channels)})" for t in rows))
    print(f"[{len(rows)} shown]", file=sys.stderr)
