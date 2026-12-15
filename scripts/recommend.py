"""Build what the web app shows: the hand-picked styles, and the heap behind them.

Reads  data/styles.json   the recommender's own picks, grouped into the styles it sees
                          in the watch history (written by the agent, not computed)
       data/catalog.json, data/history.json, data/feedback.json
Writes web/data/recs.json, and web/data/stats.json through stats.py

    python3 scripts/recommend.py

The styles are passed through as written; this script only attaches catalog details
and drops picks that can no longer be watched anywhere. The heap is everything else, ranked
by formula (0-100) for when the picks run out, keeping the top KEEP per service, counted
apart for what the subscription includes, what costs extra, and what needs one of the
service's add-on channels:
  taste     how over-represented a title's genres are in what was watched,
            weighted by how much of each title was watched and how recently
  neighbors how close it sits to specific watched titles (genres, plot wording,
            people, era)
  people    directors / lead cast who recur in the history
  quality   IMDb score shrunk toward the mean when votes are few, plus Rotten Tomatoes
"""
import collections
import datetime
import json
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import history  # noqa: E402
import jw  # noqa: E402
import paths  # noqa: E402

DATA = paths.DATA
OUT = paths.WEB_DATA / "recs.json"

HALF_LIFE_YEARS = 5.0
MIN_VOTES = 1000
KEEP = 1500
WEIGHTS = {"taste": 0.34, "neighbors": 0.22, "people": 0.08, "quality": 0.36}
GENRE_BIT = {g: 1 << i for i, g in enumerate(jw.GENRES)}
# "Made in Europe" is a provenance tag, not a taste signal.
TASTE_GENRES = [g for g in jw.GENRES if g != "eur"]


def load_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def year_frac(date):
    d = datetime.date.fromisoformat(date)
    return d.year + d.timetuple().tm_yday / 366.0


def engagement(rec):
    """How much a watch says about taste. One abandoned episode says little."""
    if rec["type"] == "movie":
        return min(2.0, 1.0 + 0.5 * (rec["plays"] - 1))
    e = rec["episodes"]
    for limit, w in ((1, 0.3), (3, 0.6), (7, 1.0), (15, 1.6), (39, 2.2)):
        if e <= limit:
            return w
    return 3.0


def watch_weight(rec, now):
    return engagement(rec) * 0.5 ** ((now - year_frac(rec["last"])) / HALF_LIFE_YEARS)


def mask(genres):
    m = 0
    for g in genres:
        if g in GENRE_BIT and g != "eur":
            m |= GENRE_BIT[g]
    return m


def popcount(x):
    return bin(x).count("1")


STOP = set("""the and for with that this from his her their they she him has have had was were are but not
who whom whose when where what which while into out over after before about them then than its it's all one
two new must will can find finds life world story young man woman set series film movie show season year years
own way get gets take takes make makes become becomes becoming himself herself each other only also more most
back down off through between during against being been just time day soon ever comes come goes help turns""".split())


def terms(t):
    """Plot keywords of a title: lowercased words, light de-pluralising, no filler."""
    words = re.findall(r"[a-z][a-z'’]+", f"{t.get('title') or ''} {t.get('desc') or ''}".lower())
    out = collections.Counter()
    for w in words:
        w = w.replace("’", "'").split("'")[0]
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) >= 3 and w not in STOP:
            out[w] += 1
    return out


def tfidf(counts, idf):
    vec = {w: (1 + math.log(c)) * idf[w] for w, c in counts.items() if w in idf}
    n = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {w: v / n for w, v in vec.items()}


RATING_GROUPS = {
    "G": "G", "PG": "PG", "PG-13": "PG-13", "R": "R", "NC-17": "NC-17",
    "TV-Y": "TV-Y", "TV-Y7": "TV-Y7", "TVY7": "TV-Y7", "TV-Y7-FV": "TV-Y7",
    "TV-G": "TV-G", "TV-PG": "TV-PG", "TV-14": "TV-14", "TV-MA": "TV-MA",
}


def rating_group(raw):
    """US ratings as-is; blank, NR and foreign schemes all land in 'NR'."""
    return RATING_GROUPS.get((raw or "").upper(), "NR")


def quality(t, mean_score):
    """0..1. Bayesian IMDb average blended with Rotten Tomatoes when present."""
    v = t.get("votes") or 0
    r = t.get("imdb") or mean_score
    if r > 8.5:  # the 9+ tail is mostly small, devoted audiences
        r = 8.5 + 0.3 * (r - 8.5)
    bayes = (v * r + 3000 * mean_score) / (v + 3000)
    q = (bayes - 5.0) / 3.5
    if t.get("rt") is not None:
        q = 0.75 * q + 0.25 * (t["rt"] / 100.0)
    return max(0.0, min(1.0, q))


def verdict_of(mark):
    """A saved mark is the bare verdict, or {"verdict": ..., "date": ...} when it carries a date."""
    return mark.get("verdict") if isinstance(mark, dict) else mark


def segments(title):
    """A title's parts either side of a colon or dash, three words or longer:
    "Starfall: Episode III - Return of the Exile" -> ["Return of the Exile"]."""
    parts = [p.strip() for p in re.split(r":| - ", title)]
    return [p for p in parts[1:] if len(history.norm(p).split()) >= 3]


def seen_keys(hist, feedback):
    """Ids and (type, normalised name) pairs for everything already watched or marked.
    Ids include IMDb ids, which catch the same work listed under another title."""
    ids = {r["meta"]["id"] for r in hist if r.get("meta")} | set(feedback)
    ids |= {r["meta"]["imdb_id"] for r in hist if r.get("meta") and r["meta"].get("imdb_id")}
    names = {(r["type"], history.norm(r["name"])) for r in hist}
    names |= {(r["meta"]["type"], history.norm(r["meta"]["title"])) for r in hist if r.get("meta")}
    # "Starfall: The Iron Moon Rises" was watched, so "The Iron Moon Rises" was too.
    names |= {(r["type"], history.norm(seg)) for r in hist for seg in segments(r["name"])}
    # "Captain Vell and the Thieves of the Sunken Bell" was watched, so "Thieves of the Sunken Bell" was too.
    for typ, name in list(names):
        words = name.split()
        for i in range(1, len(words) - 3):
            names.add((typ, " ".join(words[i:])))
    return ids, names


def is_seen(t, ids, names):
    if t["id"] in ids or (t.get("imdb_id") and t["imdb_id"] in ids):
        return True
    return any((t["type"], history.norm(n)) in names for n in [t["title"]] + segments(t["title"]))


CARD_FIELDS = ("id", "type", "title", "year", "released", "desc", "genres", "rating", "runtime",
               "seasons", "poster", "jw", "imdb", "rt", "services", "extra", "channels")


def card(t):
    """The fields the web app shows for one title. `services` is where the subscription
    includes it; `extra` is where it can be rented or bought on top; `channels` is the add-on
    channels that carry it, under the service that sells them."""
    rec = {k: t.get(k) for k in CARD_FIELDS}
    rec["extra"] = rec["extra"] or {}
    rec["channels"] = rec["channels"] or {}
    rec["rg"] = rating_group(t["rating"])
    return rec


def offered(t):
    """Can the title be watched somewhere: included, for rent or sale, or on a channel."""
    return bool(t["services"] or t.get("extra") or t.get("channels"))


def find_pick(pick, titles):
    """The catalog record for a pick written as "find": [type, title, first year], or None.
    Picks from a service whose catalog has not been downloaded yet are written this way."""
    typ, name, year = pick["find"]
    want = history.norm(name)
    hits = [t for t in titles if t["type"] == typ and history.norm(t["title"]) == want
            and abs((t.get("year") or 0) - year) <= 1]
    return max(hits, key=lambda t: t.get("votes") or 0) if hits else None


def build_styles(styles, titles):
    """Attach catalog details to each hand-picked title.

    Returns the styles, the picks that can no longer be watched on any service
    (included, for extra, or on a channel), and the picks whose title is not in the catalog yet."""
    by_id = {t["id"]: t for t in titles}
    out, gone, waiting = [], [], []
    for s in styles:
        picks = []
        for p in s["picks"]:
            label = f"{s['name']}: {p.get('title') or p.get('id')}"
            if "id" in p:
                t = by_id.get(p["id"])
            else:
                t = find_pick(p, titles)
                if not t:
                    waiting.append(label)
                    continue
            if not t or not offered(t):
                gone.append(label)
                continue
            if t["id"] not in {x["id"] for x in picks}:
                picks.append({**card(t), "note": p["note"]})
        out.append({"id": s["id"], "name": s["name"], "read": s["read"],
                    "evidence": s.get("evidence", []), "picks": picks})
    return out, gone, waiting


def shelves(r):
    """Where a card counts toward the heap: each service that includes it, or, when none
    does, each service that sells it (kept apart, as "$amp") and each service whose add-on
    channels carry it (kept apart too, as "+amp")."""
    return list(r["services"]) or (["$" + c for c in r.get("extra") or {}]
                                    + ["+" + c for c in r.get("channels") or {}])


def keep_per_service(ranked, keep):
    """From best-first cards, keep each one that is in the top `keep` of a shelf it is on."""
    count = collections.Counter()
    out = []
    for r in ranked:
        on = shelves(r)
        if any(count[c] < keep for c in on):
            out.append(r)
            count.update(on)
    return out


def build_watched(hist, styles):
    """One card per watched title, most recently watched first, tagged with the style the
    agent filed it under. The web app shows these greyed at the end of each row."""
    style_of = {key: s["id"] for s in styles for key in s.get("watched", [])}
    cards = {}
    for r in sorted(hist, key=lambda r: r["last"], reverse=True):
        m = r.get("meta")
        style = style_of.get(r["key"])
        if m:
            rec = card(m)
        elif style:
            rec = dict.fromkeys(CARD_FIELDS)
            rec.update(id="h:" + r["key"], type=r["type"], title=r["name"], genres=[], services={}, extra={},
                       channels={}, rg="NR")
        else:
            continue  # unidentified and unfiled: nowhere to show it
        prior = cards.get(rec["id"])
        if prior:  # the same title exported under two names; the newer watch is already in
            prior["style"] = prior["style"] or style
            continue
        rec["last"] = r["last"]
        rec["style"] = style
        cards[rec["id"]] = rec
    return list(cards.values())


def build_profile(hist, now):
    """Genre lift and recurring people from the watched titles that were identified."""
    genre_w = collections.Counter()
    people_w = collections.Counter()
    people_n = collections.Counter()
    total = 0.0
    watched = []
    for rec in hist:
        m = rec.get("meta")
        if not m:
            continue
        w = watch_weight(rec, now)
        total += w
        for g in m["genres"]:
            genre_w[g] += w
        for p in set(m["directors"] + m["cast"][:4]):
            people_w[p] += w
            people_n[p] += 1
        watched.append({
            "name": m["title"], "id": m["id"], "type": m["type"], "w": w,
            "mask": mask(m["genres"]), "year": m.get("year") or 0,
            "people": set(m["directors"] + m["cast"][:4]), "terms": terms(m),
        })
    return genre_w, people_w, people_n, total, watched


def main():
    cat = load_json(DATA / "catalog.json", None)
    hist = load_json(DATA / "history.json", None)
    if cat is None or hist is None:
        sys.exit("Run scripts/fetch_catalog.py and scripts/enrich_history.py first.")
    styles_src = load_json(DATA / "styles.json", [])
    feedback = load_json(DATA / "feedback.json", {})
    titles = cat["titles"]
    now = year_frac(max(r["last"] for r in hist))

    genre_w, people_w, people_n, total, watched = build_profile(hist, now)

    # Titles marked in the app count as watched: liked ones teach taste, the rest are just hidden.
    by_id = {t["id"]: t for t in titles}
    for tid, saved in feedback.items():
        t = by_id.get(tid)
        if t and verdict_of(saved) == "liked":
            total += 1.5
            for g in t["genres"]:
                genre_w[g] += 1.5
            watched.append({"name": t["title"], "id": tid, "type": t["type"], "w": 1.5,
                            "mask": mask(t["genres"]), "year": t.get("year") or 0,
                            "people": set(t["directors"] + t["cast"][:4]), "terms": terms(t)})

    # Genre lift: share of watching vs share of the catalog, log-scaled to -1..1.
    cat_share = collections.Counter()
    for t in titles:
        for g in t["genres"]:
            cat_share[g] += 1
    lift = {}
    for g in TASTE_GENRES:
        pu = genre_w[g] / total
        pc = cat_share[g] / len(titles)
        lift[g] = max(-1.0, min(1.0, math.log2((pu + 0.01) / (pc + 0.01)) / 1.5))
    share = {g: genre_w[g] / total for g in TASTE_GENRES}
    top_share = max(share.values())

    # People who recur (2+ watched titles) are a signal; one-offs are noise.
    fav_people = {p: w for p, w in people_w.items() if people_n[p] >= 2}
    people_cap = sorted(fav_people.values(), reverse=True)[9] if len(fav_people) > 10 else 1.0

    seen_ids, seen_names = seen_keys(hist, feedback)
    styles, gone, waiting = build_styles(styles_src, titles)
    watched_cards = build_watched(hist, styles_src)
    picked = {p["id"] for s in styles for p in s["picks"]}

    scored_votes = [t["imdb"] for t in titles if t.get("imdb") and (t.get("votes") or 0) >= MIN_VOTES]
    mean_score = sum(scored_votes) / len(scored_votes)
    max_w = max(w["w"] for w in watched)

    # Plot-keyword index over the watched titles, so each candidate only touches
    # the watched titles it shares words with.
    doc_terms = {t["id"]: terms(t) for t in titles}
    df = collections.Counter()
    for c in list(doc_terms.values()) + [w["terms"] for w in watched]:
        df.update(c.keys())
    n_docs = len(doc_terms) + len(watched)
    idf = {w: math.log(n_docs / n) for w, n in df.items() if 2 <= n <= n_docs * 0.2}
    index = collections.defaultdict(list)
    for i, w in enumerate(watched):
        for term, weight in tfidf(w["terms"], idf).items():
            index[term].append((i, weight))

    out = []
    for t in titles:
        if not offered(t) or t["id"] in picked or is_seen(t, seen_ids, seen_names):
            continue
        if not t.get("imdb") or (t.get("votes") or 0) < MIN_VOTES:
            continue
        genres = [g for g in t["genres"] if g in lift]
        if not genres:
            continue

        # taste: blend of lift (distinctiveness) and raw share (volume)
        g_lift = [lift[g] for g in genres]
        g_share = [share[g] / top_share for g in genres]
        taste = 0.5 * (0.6 * sum(g_lift) / len(g_lift) + 0.4 * max(g_lift)) + 0.5
        taste = 0.85 * taste + 0.15 * (sum(g_share) / len(g_share))

        # neighbors: nearest watched titles by genre overlap, shared people, era
        tm = mask(t["genres"])
        tpeople = set(t["directors"] + t["cast"][:4])
        ty = t.get("year") or 0
        text = collections.defaultdict(float)
        for term, weight in tfidf(doc_terms[t["id"]], idf).items():
            for i, ww in index.get(term, ()):
                text[i] += weight * ww
        near = []
        for i, w in enumerate(watched):
            inter = popcount(tm & w["mask"])
            cos = text.get(i, 0.0)
            if not inter and cos < 0.12:
                continue
            genre_sim = inter / popcount(tm | w["mask"]) if inter else 0.0
            sim = 0.6 * genre_sim + 0.4 * min(1.0, cos / 0.25)
            if w["type"] == t["type"]:
                sim *= 1.1
            if ty and w["year"] and abs(ty - w["year"]) <= 8:
                sim *= 1.05
            shared = tpeople & w["people"]
            if shared:
                sim += 0.25
            if sim >= 0.42:
                near.append((sim * (0.55 + 0.45 * math.sqrt(w["w"] / max_w)), w["name"], bool(shared)))
        near.sort(reverse=True)
        top = []
        for n in near:  # one mention per watched title (a show and its movie share a name)
            if n[1] not in [x[1] for x in top]:
                top.append(n)
            if len(top) == 3:
                break
        neighbors = min(1.0, sum(s for s, _, _ in top) / 3.0 / 0.75) if top else 0.0

        ppl_hits = sorted(((fav_people[p], p) for p in tpeople if p in fav_people), reverse=True)
        people = min(1.0, sum(w for w, _ in ppl_hits) / people_cap) if ppl_hits else 0.0

        q = quality(t, mean_score)
        score = 100 * (WEIGHTS["taste"] * taste + WEIGHTS["neighbors"] * neighbors
                       + WEIGHTS["people"] * people + WEIGHTS["quality"] * q)

        rec = card(t)
        rec["score"] = round(score, 1)
        rec["because"] = [n for _, n, _ in top]
        out.append(rec)

    out.sort(key=lambda r: r["score"], reverse=True)
    heap = keep_per_service(out, KEEP)
    shown = {c for r in heap + [p for s in styles for p in s["picks"]]
             for c in list(r["services"]) + list(r["extra"]) + list(r["channels"])}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "built": paths.today().isoformat(),
        "catalog_fetched": cat["fetched"],
        "genre_names": jw.GENRES,
        "services": {c: name for c, name in jw.SERVICES.items() if c in shown},
        "styles": styles,
        "heap": heap,
        "watched": watched_cards,
    }, separators=(",", ":")))
    import stats  # here, not at the top: stats is also a script of its own
    stats.write()
    for g in gone:
        print("pick no longer on any service, included, for extra or on a channel; dropped:", g)
    if waiting:
        print(f"{len(waiting)} picks wait for their service's catalog (run fetch_catalog.py):", "; ".join(waiting))
    print(f"{len(styles)} styles, {len(picked)} picks, {len(watched_cards)} watched; heap of {len(heap)} from {len(out)} scored -> {OUT}")
    return styles, heap


if __name__ == "__main__":
    main()
