"""Build a synthetic household into demo/, so recco can be run, tested and shown without anyone's
real watch history.

    python3 scripts/demo.py               # builds demo/ (a few seconds, no network)
    python3 scripts/demo.py --real        # the same household watching real titles (for screenshots)
    python3 serve.py --demo               # then http://127.0.0.1:8765 shows it, whichever mode built it

Two modes. The default invents everything: the catalog of about 340 films and series with their
cast, prices, add-on channels (real channel codes, invented titles) and generated SVG posters, five
years of plays on Prime, Netflix and Hulu, the styles and picks, and a few marks. Tests use it.

--real (build(folder, catalog=path) in code; `--catalog PATH`, default data/catalog.json) takes the
catalog instead from a JustWatch catalog file: about the same number and mix of well-known titles,
chosen by genre, type, year, score and popularity (RealCatalog), each record kept as it is (title,
cast, scores, poster URL, services, prices, channels). Nothing is invented on top of those records
and no posters are drawn. The household is still invented: which titles it watched, when, how many
episodes (the episodes in a season are invented, the number of seasons is the record's), its styles,
picks and marks. That catalog file is the only file outside the demo folder the build reads: the
household's own history, styles, marks and web data are never opened (an audit hook refuses them).

Either build is seeded, so two builds from the same inputs are byte for byte the same.

Only the inputs are made up here. They go through the real pipeline, run with RECCO_HOME set to
the demo folder (scripts/paths.py), the clock frozen (RECCO_NOW) and the network refused
(RECCO_OFFLINE, plus a guard on sockets): fetch_catalog merges the catalog and records the
catalog checks, imports.add reads the three exports, enrich_history identifies the titles from
the local catalog, recommend.main writes recs.json and stats.json, and refresh.write the report.
The episode counts that scripts/episodes.py would ask JustWatch for are written straight from the
invented seasons, with a few series left without counts.
"""
import colorsys
import csv
import datetime
import io
import json
import math
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
from xml.sax.saxutils import escape

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT = ROOT / "demo"
MARKER = ".recco-demo"
SEED = 1729
TODAY = datetime.date(2026, 12, 10)
START = datetime.date(2021, 12, 6)
END = datetime.date(2026, 12, 6)                                     # last play on file
BREAK = (datetime.date(2023, 7, 1), datetime.date(2023, 8, 31))       # two months of nothing
STREAKS = [(datetime.date(2022, 4, 2), datetime.date(2022, 4, 13)),
           (datetime.date(2024, 12, 20), datetime.date(2025, 1, 8)),
           (datetime.date(2026, 2, 2), datetime.date(2026, 2, 15))]
YEAR_WEIGHT = {2021: 0.5, 2022: 0.6, 2023: 0.8, 2024: 1.3, 2025: 1.45, 2026: 1.25}
REFRESHED = "2026-12-07T04:15:00"                                     # the weekly catalog check, a Monday
DAY = datetime.timedelta(days=1)
CATALOG = ROOT / "data" / "catalog.json"                              # --real reads this, and only this


class NoCatalog(Exception):
    """The catalog --real was given is missing or unreadable."""


# ---------------------------------------------------------------- the build


def _check_catalog(path):
    try:
        with open(path, encoding="utf-8") as f:
            titles = json.load(f).get("titles")
        if not isinstance(titles, list) or not titles:
            raise ValueError("no titles")
    except (OSError, ValueError, AttributeError) as e:
        raise NoCatalog(f"no usable catalog at {path} ({e.__class__.__name__}): "
                        "run python3 scripts/fetch_catalog.py first") from None


def build(folder=DEFAULT, catalog=None):
    """Build the demo household into `folder` and return a summary of what is in it.

    With `catalog` (a path to a catalog.json), the titles are real ones taken from that file
    instead of invented ones; a missing or unreadable file raises NoCatalog before anything is
    written. The pipeline runs in a child Python with RECCO_HOME=folder, so every script writes
    into the folder and nowhere else. A folder that holds data/ or web-data/ not made by this build
    is refused rather than cleared."""
    folder = pathlib.Path(folder).expanduser().resolve()
    if folder == ROOT or folder in ROOT.parents:
        raise ValueError(f"refusing to build the demo into {folder}: it would sit on the real data")
    held = [folder / "data", folder / "web-data"]
    if any(p.exists() for p in held) and not (folder / MARKER).exists():
        raise ValueError(f"{folder} already holds data/ or web-data/ that the demo did not make; not touching it")
    stage = ["--stage", str(folder)]
    if catalog is not None:
        catalog = pathlib.Path(catalog).expanduser().resolve()
        _check_catalog(catalog)
        stage += ["--catalog", str(catalog)]
    for p in held:
        shutil.rmtree(p, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER).write_text("Built by scripts/demo.py. Safe to delete; rebuilt on every run.\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("RECCO_")}
    env.update(RECCO_HOME=str(folder), RECCO_OFFLINE="1", PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve())] + stage,
                          env=env, capture_output=True, text=True, timeout=300)
    if done.returncode:
        raise RuntimeError("the demo build failed:\n" + done.stdout[-2000:] + done.stderr[-4000:])
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("SUMMARY ")]
    return json.loads(lines[-1][len("SUMMARY "):])


def _refuse_network():
    """The demo never goes online: any socket connection or name lookup fails at once."""
    import socket

    def refuse(*args, **kwargs):
        raise OSError("the demo build does not use the network")
    socket.socket.connect = refuse
    socket.socket.connect_ex = refuse
    socket.create_connection = refuse
    socket.getaddrinfo = refuse


def _clock(stamp):
    os.environ["RECCO_NOW"] = stamp


def _guard_files(allowed=None):
    """The household's own data stays shut: opening or listing anything under the repository's
    data/ or web/data/ fails, except the one catalog file a real-mode build was given."""
    blocked = [str(ROOT / "data"), str(ROOT / "web" / "data")]
    allowed = str(allowed) if allowed else None

    def hook(event, args):
        if event not in ("open", "os.listdir", "os.scandir") or not args:
            return
        if not isinstance(args[0], (str, bytes, os.PathLike)):
            return
        p = os.path.abspath(os.fsdecode(args[0]))
        if p != allowed and any(p == b or p.startswith(b + os.sep) for b in blocked):
            raise PermissionError(f"the demo build does not read the household's data ({p})")
    sys.addaudithook(hook)


def _stage(folder, catalog=None):
    """Run inside the child: make the inputs and put them through the real scripts."""
    _refuse_network()
    _guard_files(catalog)
    sys.path.insert(0, str(HERE))
    import paths
    if paths.HOME != folder or paths.DATA in (ROOT / "data", ROOT / "web" / "data"):
        raise SystemExit(f"RECCO_HOME is not the demo folder ({paths.HOME}); stopping")
    import enrich_history
    import fetch_catalog
    import history
    import imports
    import jw
    import recommend
    import refresh
    assert jw.OFFLINE, "the demo build runs offline"

    rng = random.Random(SEED)
    if catalog:
        real = json.loads(pathlib.Path(catalog).read_text(encoding="utf-8"))
        cat = RealCatalog(rng, real["titles"], history.norm, lambda title: _risky(title, imports))
        source = f"Demo household on real titles ({real.get('source') or 'catalog'})"
    else:
        cat = Catalog(rng)
        source = "Demo catalog (invented)"
    plays = Watching(rng, cat).run()
    early = [(d, t["title"]) for d, _, t, _, _ in plays if d < _released(t)]
    if early:
        raise SystemExit(f"plays before the title came out: {early[:5]}")
    titles = cat.final()
    if cat.real:
        on = {e["code"] for t in titles + cat.retired for es in (t.get("channels") or {}).values() for e in es}
        libraries = list(jw.SERVICES) + list(jw.STORES) + [c for c in jw.CHANNELS if c in on]
    else:
        add_channels(titles, cat, jw)
        libraries = list(jw.SERVICES) + list(jw.STORES) + list(DEMO_CHANNELS)

    # The catalog, as last Monday's check left it: merged over the week before, each library recorded.
    _clock(REFRESHED)
    paths.DATA.mkdir(parents=True, exist_ok=True)
    old = cat.last_week(titles)
    fetch_catalog.save({"titles": old, "fetched": {c: "2026-11-30" for c in libraries}, "source": source})
    before = refresh.snapshot(old, libraries)
    fresh = {t["id"]: t for t in titles}
    merged = fetch_catalog.merge(old, fresh, libraries)
    out = {"titles": merged, "fetched": {}, "source": source}
    start = datetime.datetime.fromisoformat(REFRESHED)
    for i, code in enumerate(libraries):
        _clock((start + datetime.timedelta(minutes=3 * i)).isoformat())
        out["fetched"][code] = paths.today().isoformat()
        fetch_catalog.record_run(code, fetch_catalog.library_ids(old, code), fetch_catalog.library_ids(merged, code))
        if code in jw.CHANNELS:
            fetch_catalog.record_channels(jw.CHANNELS[code]["parent"], merged)
    finished = (start + datetime.timedelta(minutes=3 * len(libraries) + 1)).isoformat()
    fetch_catalog.save(out)
    if not cat.real:
        _write_posters(paths.WEB_DATA / "posters", merged)

    # The three services' exports, through the real importers. Prime was uploaded twice.
    files = exports(plays)
    _clock("2025-06-02T20:41:00")
    imports.add("amp", files["amp_early"], "prime-watch-history.csv")
    _clock("2026-12-08T21:05:00")
    imports.add("amp", files["amp"], "prime-watch-history.csv")
    _clock("2026-12-09T19:30:00")
    imports.add("nfx", files["nfx"], "NetflixViewingHistory.csv")
    _clock("2026-12-09T19:34:00")
    imports.add("hlu", files["hlu"], "hulu-watch-history.csv")

    # What the agent wrote: the styles and picks, and the marks made in the app.
    _clock("2026-12-10T08:30:00")
    hist = history.load()
    styles = make_styles(cat, merged, hist, history)
    (paths.DATA / "styles.json").write_text(json.dumps(styles, indent=1))
    feedback = make_feedback(cat, merged, hist, styles)
    (paths.DATA / "feedback.json").write_text(json.dumps(feedback, indent=1, sort_keys=True))

    found = enrich_history.run(lambda *a: None)
    if found["unmatched"] or found["looked_up"]:
        raise SystemExit(f"titles the demo catalog does not hold: {found['unmatched']}")
    hist = json.loads((paths.DATA / "history.json").read_text())
    counts = make_episodes(cat, hist, plays)
    (paths.DATA / "episodes.json").write_text(json.dumps(counts, indent=0, sort_keys=True))
    recommend.main()

    # The report of the weekly refresh, in refresh.py's own shape.
    _clock(REFRESHED)
    report = {"started": refresh.now(), "finished": None, "ok": True, "error": None,
              "libraries": {c: refresh.diff(before[c], merged, c) for c in libraries},
              "picks_rescued": [], "picks_gone": recommend.build_styles(styles, merged)[1], "rebuilt": True,
              "channels_waiting": []}
    _clock(finished)
    report["finished"] = refresh.now()
    refresh.write(report)

    recs = json.loads(recommend.OUT.read_text())
    stats = json.loads((paths.WEB_DATA / "stats.json").read_text())
    summary = {
        "mode": "real" if cat.real else "invented", "source": source,
        "folder": str(folder), "titles": len(merged),
        "films": sum(t["type"] == "movie" for t in merged), "series": sum(t["type"] == "tv" for t in merged),
        "plays": sum(len(p) for t in stats["titles"] for p in t["plays"].values()),
        "plays_by_service": {c: sum(len(t["plays"].get(c, [])) for t in stats["titles"]) for c in ("amp", "nfx", "hlu")},
        "watched": found["watched"], "styles": len(recs["styles"]),
        "picks": sum(len(s["picks"]) for s in recs["styles"]),
        "extra_picks": sum(1 for s in recs["styles"] for p in s["picks"] if not p["services"] and p["extra"]),
        "channel_picks": sum(1 for s in recs["styles"] for p in s["picks"] if not p["services"] and not p["extra"]),
        "channel_titles": sum(1 for t in merged if t.get("channels")),
        "heap": len(recs["heap"]), "marks": len(feedback),
        "episode_counts": sum(1 for e in counts.values() if e["seasons"]),
        "per_style": {s["id"]: {"picks": len(s["picks"]), "watched": len(s["watched"])} for s in styles},
    }
    print("SUMMARY " + json.dumps(summary))


# ---------------------------------------------------------------- invented names

FIRST = ["Odalys", "Bram", "Ines", "Tobiah", "Maelle", "Corwin", "Sabine", "Ezra", "Liesl", "Anouk", "Dashiell",
         "Wren", "Ottilie", "Caspian", "Mireille", "Ansel", "Tamsin", "Lucan", "Isolde", "Faro", "Hester", "Jory",
         "Perpetua", "Silas", "Brielle", "Oren", "Delphine", "Rafe", "Ilse", "Teodor", "Calla", "Emeric", "Noor",
         "Pim", "Saoirse", "Viggo", "Ondine", "Kit", "Mabyn", "Elio", "Zelie", "Huxley", "Araminta", "Bastien"]
SURNAME_A = ["Quill", "Brann", "Ost", "Vell", "Thorn", "Marr", "Pell", "Wick", "Dun", "Fenn", "Corv", "Lisk",
             "Abern", "Tamm", "Hask", "Rook", "Morr", "Gail", "Strat", "Yarr", "Kell", "Cobb", "Dray", "Ember"]
SURNAME_B = ["holt", "ane", "ery", "ick", "ford", "quist", "elle", "sby", "ard", "mere", "vane", "wright",
             "ley", "stone", "ow", "ing", "ock", "ett"]
PLACE_A = ["Korv", "Brin", "Vell", "Gors", "Quill", "Sarn", "Dell", "Morr", "Halv", "Wrenn", "Lunn", "Tarr",
           "Ebb", "Ostr", "Pell", "Carr", "Fenn", "Ysk", "Arv", "Hollin", "Mard", "Cresh", "Umber", "Lowr"]
PLACE_B = ["ane", "dle", "moor", "mar", "oway", "more", "wick", "haven", "stead", "by", "mouth", "fell", "ith",
           "ock", "aby", "ow", "ent", "esk"]
NOUNS = ["Lantern", "Ledger", "Harbor", "Signal", "Orchard", "Undertow", "Meridian", "Hollow", "Furnace", "Tide",
         "Compass", "Larkspur", "Weathervane", "Cartographer", "Bellwether", "Quarry", "Stillwater", "Parish",
         "Ferryman", "Overture", "Glasshouse", "Switchback", "Tinderbox", "Sandglass", "Afterglow", "Kestrel",
         "Lockkeeper", "Saltgrass", "Inkwell", "Ropewalk", "Foghorn", "Hayloft", "Ironwork", "Lamplighter"]
ADJ = ["Quiet", "Crooked", "Hollow", "Gilded", "Broken", "Narrow", "Patient", "Bitter", "Second", "Last", "Silver",
       "Restless", "Borrowed", "Little", "Northern", "Paper", "Velvet", "Salt", "Lost", "Lucky"]

# Per genre: title templates, one-line descriptions, and how the poster is drawn.
#   {P} place  {N} first name  {S} surname  {X} noun  {A} adjective
GENRE = {
    "crm": (["The {P} {X}", "Murder at {P}", "{N} {S} Investigates", "Inspector {S}", "Low Tide at {P}",
             "The {X} of {P}", "{S} and {S2}", "The {P} Files"],
            ["A tired inspector reopens a drowning in {P}.", "{N} {S} counts the lies in a small harbour town.",
             "Two detectives, one ledger, a town that will not talk.", "A body in the {x}, and the whole of {P} has an alibi."],
            "noir"),
    "trl": (["The {S} Protocol", "Nine Days in {P}", "{P} After Dark", "Whisper at {P}", "The {X} Room",
             "Nobody Leaves {P}"],
            ["A witness vanishes on the night train to {P}.", "{N} has one week to find the {x} before they do.",
             "A locked house, a missing key, nine guests from {P}."],
            "noir"),
    "scf": (["{P} Station", "Orbit of {P}", "The {P} Signal", "Beyond {P}", "The {S} Drift", "Children of {P}",
             "{P} Rising", "The {A} Orbit"],
            ["A relay crew hears a voice from the dark side of {P}.", "The long ship {N} wakes a century too early.",
             "On a mining moon, {N} {S} finds a {x} that should not exist.", "A signal from {P}, repeating a name."],
            "space"),
    "fnt": (["The Crown of {P}", "{N} and the {X}", "Song of {P}", "The {A} Kingdom", "The Ember Gate of {P}"],
            ["A girl from {P} steals a {x} that remembers.", "{N} must carry the crown across the {A} marshes."],
            "space"),
    "cmy": (["{N} Throws a Party", "Absolutely {S}", "The {S}s Next Door", "Meanwhile in {P}", "{N} Gets a Dog",
             "Last Orders at the {S} Arms", "Mind the {X}", "{N} and {N2} Do {P}"],
            ["{N} has one weekend to fix everything and makes it worse.", "Regulars of a pub in {P} argue about nothing.",
             "Two flatmates, one {x}, no plan.", "A wedding in {P} goes sideways, then backwards."],
            "warm"),
    "ani": (["Pip and the {X}", "{N}'s Big {X}", "The {P} Puffins", "Captain {S}", "Little {X} of {P}",
             "Moss and {N}", "The Tumbling {X}"],
            ["A small fox and a big {x} sort out the forest.", "{N} builds a {x} that flies, mostly.",
             "Puffins from {P} learn to share the beach."],
            "kids"),
    "fml": (["The {P} Treehouse", "{N} Saves Summer", "Our Friend the {X}", "A Pony Called {N}"],
            ["A family moves to {P} and finds a {x} in the attic.", "{N} and grandad build a raft."],
            "kids"),
    "drm": (["Winter at {P}", "The {S} Sisters", "What {N} Kept", "The House on {P} Lane", "A Long Way from {P}",
             "{N} {S}", "The {A} Year"],
            ["Three sisters come home to {P} to sell the house.", "{N} keeps a secret for forty years.",
             "A doctor in {P} counts the cost of one mistake."],
            "period"),
    "hst": (["The {P} Chronicle", "{N} of {P}", "The {S} Affair", "The {A} Crown of {P}"],
            ["A clerk in {P} reads the letters that start a war.", "The {S} family loses everything, twice."],
            "period"),
    "rma": (["Letters to {N}", "A Summer in {P}", "{N} and {N2}", "Love at {P}", "The {X} Between Us"],
            ["{N} writes to a stranger in {P} and keeps writing.", "A florist and a {x} maker share a wall."],
            "period"),
    "war": (["The {P} Crossing", "Winter Line at {P}", "Ninety Days to {P}"],
            ["A platoon holds a bridge at {P} for nine days.", "Radio operator {N} {S} hears the wrong orders."],
            "period"),
    "wsn": (["Ride to {P} Flats", "The {S} Gang", "Dust on {P}", "Last Stage to {P}", "{S}'s Creek", "The {A} Saddle"],
            ["A marshal rides to {P} with one bullet and a grudge.", "The {S} gang wants the {x}; the town wants quiet."],
            "dust"),
    "hrr": (["The Hollow at {P}", "Do Not Open {P}", "What Lives Under {P}", "{P} House", "The {S} Haunting"],
            ["A family rents a cottage in {P}. The cellar rents them.", "Something in the {x} learned {N}'s name."],
            "noir"),
    "doc": (["Inside {P}", "The {X} Makers of {P}", "Rivers of {P}", "{N} {S}: A Life", "Saving {P}"],
            ["A year with the last {x} makers in {P}.", "How a river town learned to flood."],
            "doc"),
    "act": (["{S}: Zero Hour", "Steel over {P}", "The {P} Job", "Thunder at {P}", "Run, {N}, Run"],
            ["One night, one vault, a crew from {P}.", "{N} {S} has to stop the convoy before dawn."],
            "action"),
    "rly": (["Who Bakes in {P}?", "{P} Island Dating", "Flip That {P} House", "The Great {P} Garden Off"],
            ["Twelve amateurs, one tent in {P}.", "Couples rebuild a house in {P} against the clock."],
            "warm"),
    "msc": (["{N} {S} Live", "The {P} Sessions", "Sing, {P}!"],
            ["A choir from {P} tries for the national final.", "{N} {S} plays the hall in {P}."],
            "warm"),
    "spt": (["Full Court at {P}", "The {P} Rovers", "{S}: Last Lap"],
            ["The worst team in {P} gets a new coach.", "A season with the {P} Rovers."],
            "action"),
}
SECOND = {"crm": ["drm", "trl"], "trl": ["crm", "drm"], "scf": ["drm", "act", "trl"], "fnt": ["act", "fml"],
          "cmy": ["rma", "drm"], "ani": ["fml", "cmy"], "fml": ["cmy", "ani"], "drm": ["rma", "hst"],
          "hst": ["drm", "war"], "rma": ["drm", "cmy"], "war": ["drm", "hst"], "wsn": ["act", "drm"],
          "hrr": ["trl"], "doc": ["hst"], "act": ["trl", "crm"], "rly": [], "msc": ["doc"], "spt": ["drm", "doc"]}

# The household's six styles, the genres that belong to each, and its troupe of recurring actors.
STYLE_GENRES = {"detectives": {"crm", "trl"}, "space": {"scf", "fnt"}, "sitcoms": {"cmy"},
                "kids": {"ani", "fml"}, "period": {"drm", "hst", "rma", "war"}, "old": {"wsn"}}

# How many generated titles of each genre, and how many of them are series.
MIX = [("crm", 36, .55), ("trl", 18, .35), ("scf", 34, .5), ("fnt", 10, .4), ("cmy", 38, .6), ("ani", 18, .5),
       ("fml", 12, .3), ("drm", 30, .5), ("hst", 12, .5), ("rma", 12, .2), ("war", 6, .2), ("wsn", 16, 0),
       ("hrr", 14, .35), ("doc", 18, .6), ("act", 18, .25), ("rly", 7, 1), ("msc", 5, .2), ("spt", 6, .5)]
OLD_NOIR = 10            # black-and-white crime films, 1950s and 60s

SERVICE_WEIGHT = {"amp": 30, "nfx": 25, "hlu": 18, "dnp": 7, "mxx": 8, "atp": 4, "pmp": 4, "pct": 4}
WATCHED_ON = ("amp", "nfx", "hlu")

# The titles the household's history is built around, written by hand.
#   key: (type, title, year, released, genres, rating, runtime, seasons, episodes a season, imdb, votes, service, style)
ANCHORS = {
    "korvane": ("tv", "The Korvane Line", 2016, "2016-09-18", ["crm", "drm"], "TV-MA", 56, 6, 10, 8.6, 214000, "amp", "detectives"),
    "saltmarsh": ("tv", "Saltmarsh Division", 2019, "2019-02-03", ["crm", "trl"], "TV-14", 48, 4, 8, 8.1, 96000, "hlu", "detectives"),
    "halcyon": ("tv", "Halcyon Drift", 2020, "2020-04-24", ["scf", "drm"], "TV-14", 52, 4, 10, 8.4, 188000, "nfx", "space"),
    "quillmar": ("tv", "The Quillmar Signal", 2026, "2026-10-02", ["scf", "trl"], "TV-14", 47, 1, 8, 7.9, 41000, "nfx", "space"),
    "vell": ("movie", "The Long Quiet at Vell Station", 2025, "2025-11-14", ["scf", "drm"], "PG-13", 128, None, None, 7.7, 63000, "amp", "space"),
    "gorsewick": ("tv", "The Gorsewick Arms", 2012, "2012-01-09", ["cmy"], "TV-PG", 24, 7, 12, 8.3, 152000, "hlu", "sitcoms"),
    "brindle": ("movie", "A Very Brindlemoor Christmas", 2018, "2018-11-30", ["cmy", "rma"], "PG", 97, None, None, 6.1, 22000, "amp", "sitcoms"),
    "tumblebun": ("tv", "Tumblebun Island", 2021, "2021-05-03", ["ani", "fml"], "TV-Y", 11, 3, 26, 7.8, 5400, "amp", "kids"),
    "wobble": ("tv", "Captain Wobble's Rocket", 2022, "2022-03-11", ["ani", "fml", "cmy"], "TV-Y7", 22, 2, 20, 7.4, 3900, "nfx", "kids"),
    "pip": ("movie", "Pip and the Lantern Moth", 2019, "2019-07-12", ["ani", "fml"], "G", 84, None, None, 7.6, 48000, "nfx", "kids"),
    "hartwell": ("tv", "The Hartwell Inheritance", 2018, "2018-10-07", ["drm", "hst", "rma"], "TV-14", 58, 3, 8, 8.2, 71000, "amp", "period"),
    "calloway": ("movie", "Ride to Calloway Flats", 1957, "1957-06-21", ["wsn"], "", 94, None, None, 7.9, 18000, "amp", "old"),
    "dellmore": ("movie", "Smoke over Dellmore", 1953, "1953-03-12", ["crm", "trl"], "", 88, None, None, 7.8, 12500, "amp", "old"),
}

ANCHOR_IDS = tuple(f"demo-{k}" for k in ANCHORS)


class Catalog:
    """The invented catalog: every title, as fetch_catalog would have saved it."""
    real = False
    anchor_ids = frozenset(ANCHOR_IDS)

    def lead(self, t):
        """The genre a title is mainly filed under (the first, in an invented record)."""
        return t["genres"][0]

    def watchable(self, t):
        return True

    def __init__(self, rng):
        self.rng = rng
        self.names, self.people, self.count = set(), [], 0
        self.watched_ids = set()
        self.places = self._places(60)
        self.troupes = {s: [self._person() for _ in range(9)] for s in STYLE_GENRES}
        self.crowd = [self._person() for _ in range(70)]
        self.directors = [self._person() for _ in range(40)]
        self.titles, self.by_key, self.style_of, self.eps = [], {}, {}, {}
        for key, a in ANCHORS.items():
            self.by_key[key] = self._anchor(key, *a)
        for genre, n, tv_share in MIX:
            for _ in range(n):
                self._filler(genre, "tv" if rng.random() < tv_share else "movie")
        for _ in range(OLD_NOIR):
            self._filler("crm", "movie", old=True)
        self.retired = [self._filler(rng.choice(["crm", "cmy", "drm", "act", "doc"]), "movie", keep=False)
                        for _ in range(14)]
        self.unseen = self._reserve()

    def _reserve(self):
        """Titles the household has not seen: the best of each style (the agent's picks come from
        these) and a handful of others, so the heap has something to rank."""
        out = set()
        for sid in STYLE_GENRES:
            pool = sorted((t for t in self.titles if _style_of(t, self) == sid and t["id"] not in self.anchor_ids
                           and (t.get("votes") or 0) >= 1500), key=_strength)
            inc, extra = PICKS[sid]
            out |= {t["id"] for t in [t for t in pool if t["services"]][:inc + 3]}
            out |= {t["id"] for t in [t for t in pool if not t["services"]][:extra + 1]}
        rest = sorted(t["id"] for t in self.titles if t["id"] not in out and t["id"] not in self.anchor_ids)
        return out | set(random.Random(SEED + 11).sample(rest, 30))

    # names
    def _places(self, n):
        out = []
        while len(out) < n:
            p = self.rng.choice(PLACE_A) + self.rng.choice(PLACE_B)
            if p not in out:
                out.append(p)
        return out

    def _surname(self):
        return self.rng.choice(SURNAME_A) + self.rng.choice(SURNAME_B)

    def _person(self):
        while True:
            name = f"{self.rng.choice(FIRST)} {self._surname()}"
            if name not in self.people:
                self.people.append(name)
                return name

    def _fill(self, template):
        r = self.rng
        n1, n2 = r.sample(FIRST, 2)
        s1, s2 = self._surname(), self._surname()
        x = r.choice(NOUNS)
        return template.format(P=r.choice(self.places), N=n1, N2=n2, S=s1, S2=s2, X=x, x=x.lower(), A=r.choice(ADJ))

    # records
    def _scores(self, imdb=None, votes=None):
        r = self.rng
        imdb = imdb or round(min(8.9, max(4.3, r.gauss(6.7, 0.75))), 1)
        votes = votes or int(min(900000, max(400, math.exp(r.gauss(9.6, 1.2)))))
        rt = int(min(100, max(4, imdb * 13 - 25 + r.gauss(0, 10)))) if r.random() < 0.7 else None
        return {"imdb": imdb, "votes": votes, "tmdb": round(min(9.5, max(3.5, imdb + r.gauss(0, 0.3))), 1),
                "pop": round(votes / 900 + r.random() * 8, 3), "rt": rt}

    def _offers(self, tid, included=True, store_share=0.45):
        r = self.rng
        services, extra = {}, {}
        if included:
            codes = list(SERVICE_WEIGHT)
            first = r.choices(codes, [SERVICE_WEIGHT[c] for c in codes])[0]
            chosen = {first}
            if r.random() < 0.22:
                chosen.add(r.choices(codes, [SERVICE_WEIGHT[c] for c in codes])[0])
            services = {c: f"https://example.com/watch/{c}/{tid}" for c in SERVICE_WEIGHT if c in chosen}
        if not included or r.random() < store_share:
            for store in ("amp", "atp"):
                if store == "amp" or r.random() < 0.5 or not extra:
                    deal = {"url": f"https://example.com/store/{store}/{tid}"}
                    if r.random() < 0.85:
                        deal["rent"] = r.choice([2.99, 3.79, 3.99, 4.99, 5.99])
                    deal["buy"] = r.choice([7.99, 9.99, 12.99, 14.99, 19.99])
                    extra[store] = deal
        return services, extra

    def _cast(self, style, lead=None):
        r = self.rng
        troupe = self.troupes.get(style) or r.choice(list(self.troupes.values()))
        n = r.randint(3, 6)
        cast = [lead] if lead else []
        while len(cast) < n:
            pool = troupe if r.random() < 0.5 else self.crowd
            p = r.choice(pool)
            if p not in cast:
                cast.append(p)
        return cast

    def _record(self, tid, typ, title, year, released, genres, rating, runtime, seasons, desc, style, scores=None,
                included=True):
        services, extra = self._offers(tid, included)
        rec = {"id": tid, "type": typ, "title": title, "year": year, "released": released, "desc": desc,
               "genres": genres, "rating": rating, "runtime": runtime, "seasons": seasons,
               "poster": f"data/posters/{tid}.svg", "jw": None}
        rec.update(scores or self._scores())
        rec.update({"imdb_id": None, "directors": [self.rng.choice(self.directors)],
                    "cast": self._cast(style), "services": services, "extra": extra})
        return rec

    def _anchor(self, key, typ, title, year, released, genres, rating, runtime, seasons, per, imdb, votes, service, style):
        tid = f"demo-{key}"
        g = genres[0]
        desc = self._fill(self.rng.choice(GENRE[g][1]))
        rec = self._record(tid, typ, title, year, released, genres, rating, runtime, seasons, desc, style,
                           dict(self._scores(imdb, votes), rt=min(100, int(imdb * 11))))
        rec["services"] = {service: f"https://example.com/watch/{service}/{tid}"}
        rec["cast"][0] = self.troupes[style][0] if key in ("korvane", "halcyon", "gorsewick", "hartwell") else rec["cast"][0]
        self.names.add(_loose(title))
        self.titles.append(rec)
        self.style_of[tid] = style
        if typ == "tv":
            self.eps[tid] = [per] * seasons
        return rec

    def _filler(self, genre, typ, old=False, keep=True):
        r = self.rng
        templates, descs, _ = GENRE[genre]
        while True:
            title = self._fill(r.choice(templates))
            if _loose(title) not in self.names:
                break
        self.names.add(_loose(title))
        self.count += 1
        tid = f"demo-{'s' if typ == 'tv' else 'm'}{self.count:03d}"
        if old or genre == "wsn":
            year = r.randint(1950, 1974)
        else:
            year = min(2026, max(1975, int(2026 - abs(r.gauss(0, 11)))))
        released = f"{year}-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"
        if released > "2026-11-20":
            released = f"{year}-0{r.randint(1, 9)}-{r.randint(10, 28)}"
        extra_genre = [g for g in SECOND[genre] if r.random() < 0.45][:1]
        genres = [genre] + extra_genre + (["eur"] if r.random() < 0.08 else [])
        kids = genre in ("ani", "fml")
        if typ == "tv":
            rating = r.choice(["TV-Y", "TV-Y7"] if kids else ["TV-PG", "TV-14", "TV-14", "TV-MA"])
            runtime = r.choice([11, 22]) if kids else r.choice([24, 30, 42, 45, 50, 55, 60])
            seasons = r.choice([1, 2, 2, 3, 3, 4, 5, 6])
        else:
            rating = r.choice(["G", "PG"] if kids else ["PG", "PG-13", "PG-13", "R", "R"])
            if year < 1968:
                rating = r.choice(["", "", "NR"])
            runtime = r.randint(78, 148)
            seasons = None
        style = next((s for s, gs in STYLE_GENRES.items() if genre in gs), None)
        if old:
            style = "old"
        rec = self._record(tid, typ, title, year, released, genres, rating, runtime, seasons,
                           self._fill(r.choice(descs)), style, included=r.random() > 0.13)
        if keep:
            self.titles.append(rec)
            self.style_of[tid] = style
            if typ == "tv":
                self.eps[tid] = [r.randint(6, 10) for _ in range(seasons)]
        return rec

    def final(self):
        return self.titles

    def last_week(self, titles):
        """The catalog as the check before found it: a few titles not added yet, a few since retired,
        and a few that were also on a service they have left."""
        r = random.Random(SEED + 7)
        added = set(r.sample(sorted(t["id"] for t in titles if t["id"] not in self.watched_ids), 16))
        out = []
        for t in titles:
            if t["id"] in added:
                continue
            t = json.loads(json.dumps(t))
            if r.random() < 0.05:
                code = r.choice([c for c in SERVICE_WEIGHT if c not in t["services"]])
                t["services"][code] = f"https://example.com/watch/{code}/{t['id']}"
                t["services"] = {c: t["services"][c] for c in SERVICE_WEIGHT if c in t["services"]}
            out.append(t)
        return out + self.retired


def _loose(title):
    """Titles that would be taken for one another: case, punctuation and a leading article ignored."""
    words = re.sub(r"[^a-z0-9]+", " ", title.lower()).split()
    return " ".join(words[1:] if words[:1] in (["the"], ["a"], ["an"]) else words)


def _released(t):
    """The day a title came out: its release date, or 1 January of its year."""
    if t.get("released"):
        return datetime.date.fromisoformat(t["released"])
    return datetime.date(t["year"], 1, 1)


# ---------------------------------------------------------------- real titles (--real)

KIDS_RATINGS = {"G", "PG", "TV-Y", "TV-Y7", "TVY7", "TV-Y7-FV", "TV-G"}
# The first play of each anchor in Watching.run: a real anchor must have come out by then.
FIRST_PLAY = {"korvane": "2022-01-10", "saltmarsh": "2023-09-09", "halcyon": "2022-03-05",
              "quillmar": "2026-10-03", "vell": "2025-11-16", "gorsewick": "2022-02-04",
              "brindle": "2022-12-20", "tumblebun": "2023-03-04", "wobble": "2024-05-04", "pip": "2023-04-15",
              "hartwell": "2022-10-02", "calloway": "2022-05-08", "dellmore": "2023-03-19"}
FRESH = {"quillmar": 120, "vell": 90}     # watched soon after it came out: preferably within these days
ON_WATCHED = 0.85                         # share of each genre's titles taken from what amp, nfx or hlu include


def real_style(t):
    """Which of the six styles a real record belongs to, from all of its genres (a JustWatch
    record lists them alphabetically, so the first says nothing), its type, year and rating."""
    g = set(t["genres"])
    if t["type"] == "movie" and t["year"] < 1975 and g & {"crm", "trl", "wsn"}:
        return "old"
    if g & {"ani", "fml"} and (t.get("rating") or "") in KIDS_RATINGS and "hrr" not in g:
        return "kids"
    if g & {"scf", "fnt"}:
        return "space"
    if g & {"crm", "trl"}:
        return "detectives"
    if "cmy" in g and (t["type"] == "tv" or not g & {"drm", "hst", "war"}):
        return "sitcoms"
    if g & {"hst", "rma", "war"}:
        return "period"
    return None


def _risky(title, imports):
    """A title the importers could split the wrong way once it is written into an export
    ('X: Part 2', 'X - Season 1', brackets, the word season or episode)."""
    if re.search(r"[()\[\]]|\s-\s|\bseasons?\b|\bepisodes?\b", title, re.I) or imports._PRIME_EP.match(title):
        return True
    return any(imports._COLON_MARK.match(p) for p in imports._colon_parts(title)[1:])


def _fame(t):
    """Best known first: well rated before the rest, then by votes and current popularity."""
    score = math.log10((t.get("votes") or 0) + 10) + 0.5 * math.log10((t.get("pop") or 0) + 1)
    return ((t.get("imdb") or 0) < 6.5, -score, t["id"])


class RealCatalog:
    """The demo's catalog taken from a real catalog file: about the same size and mix as the
    invented one, well-known titles only, each record as the file has it. Same interface as
    Catalog for the rest of the build."""
    real = True

    def __init__(self, rng, records, norm, risky):
        self.rng, self.norm = rng, norm
        self.watched_ids, self.anchor_ids, self.names, self.chosen = set(), set(), set(), set()
        self.titles, self.by_key, self.style_of, self.eps, self.leads = [], {}, {}, {}, {}
        cutoff = datetime.date.fromisoformat(REFRESHED[:10])
        ok = [t for t in records if self._eligible(t, cutoff, risky)]
        self.style = {t["id"]: real_style(t) for t in ok}
        self.ranked = sorted(ok, key=_fame)
        for key, a in ANCHORS.items():
            self._anchor(key, *a)
        old = [t for t in self.ranked if t["type"] == "movie" and self.style[t["id"]] == "old"
               and {"crm", "trl"} & set(t["genres"]) and "wsn" not in t["genres"] and t["year"] <= 1965]
        self._pick(old, OLD_NOIR, "old", "crm")
        for genre, n, tv_share in MIX:
            style = next((s for s, gs in STYLE_GENRES.items() if genre in gs), None)
            n_tv = round(n * tv_share)
            for typ, k in (("tv", n_tv), ("movie", n - n_tv)):
                pool = [t for t in self.ranked if t["type"] == typ and genre in t["genres"]
                        and self.style[t["id"]] == style]
                self._pick(pool, k, style, genre)
        # What the picks that cost extra, or need a channel, come from: the best known of each style.
        for sid in STYLE_GENRES:
            mine = [t for t in self.ranked if self.style[t["id"]] == sid and not t.get("services")]
            extra = [t for t in mine if t.get("extra")]
            channel = [t for t in mine if not t.get("extra") and t.get("channels")]
            for pool, k in ((extra, PICKS[sid][1] + 1), (channel, 1)):
                got = 0
                for t in pool:
                    if got >= k:
                        break
                    got += self._add(t, sid, self._lead_in(t, sid))
        # Titles last week's check still found and this week's did not: well known, not chosen.
        gone = [t for t in self.ranked if t["type"] == "movie" and t["id"] not in self.chosen and t.get("services")
                and {"crm", "cmy", "drm", "act", "doc"} & set(t["genres"]) and norm(t["title"]) not in self.names
                and all(c in _channel_codes() for c in _codes(t))]
        self.retired = random.Random(SEED + 13).sample(gone[:300], min(14, len(gone[:300])))
        self.unseen = Catalog._reserve(self)

    @staticmethod
    def _eligible(t, cutoff, risky):
        try:
            return bool(t.get("type") in ("movie", "tv") and t.get("title") and t.get("poster") and t.get("runtime")
                        and t.get("genres") and t.get("year") and (t.get("services") or t.get("extra") or t.get("channels"))
                        and (t["type"] == "movie" or (t.get("seasons") or 0) >= 1)
                        and _released(t) <= cutoff and not risky(t["title"]))
        except (ValueError, TypeError):
            return False

    def lead(self, t):
        return self.leads.get(t["id"]) or t["genres"][0]

    def watchable(self, t):
        """The household's other plays are of titles that one of its three services includes."""
        return any(c in t["services"] for c in WATCHED_ON)

    def _lead_in(self, t, sid):
        return next((g for g in t["genres"] if g in STYLE_GENRES[sid] | ({"crm", "trl"} if sid == "old" else set())),
                    t["genres"][0])

    def _add(self, t, style, lead, eps=None):
        name = self.norm(t["title"])
        if t["id"] in self.chosen or not name or name in self.names:
            return False
        self.chosen.add(t["id"])
        self.names.add(name)
        self.titles.append(t)
        self.style_of[t["id"]] = style
        self.leads[t["id"]] = lead
        if t["type"] == "tv":
            self.eps[t["id"]] = eps or [self.rng.randint(6, 10) for _ in range(t["seasons"])]
        return True

    def _pick(self, pool, k, style, lead):
        """k titles of the pool, best known first, most of them on amp, nfx or hlu."""
        got = 0
        on = [t for t in pool if t.get("services") and self.watchable(t)]
        for group, n in ((on, math.ceil(k * ON_WATCHED)), (pool, k)):
            for t in group:
                if got >= n:
                    break
                if t.get("services"):
                    got += self._add(t, style, lead)

    def _anchor(self, key, typ, title, year, released, genres, rating, runtime, seasons, per, imdb, votes, service, style):
        """The most popular record that fits the anchor's part in the household's history; the
        least important wishes are dropped one at a time until one fits."""
        first = datetime.date.fromisoformat(FIRST_PLAY[key])
        hard = [t for t in self.ranked if t["type"] == typ and self.style[t["id"]] == style and _released(t) <= first
                and t["id"] not in self.chosen and self.norm(t["title"]) not in self.names]
        wishes = [
            lambda t: genres[0] in t["genres"],
            lambda t: typ == "movie" or t["seasons"] >= seasons,
            lambda t: key not in FRESH or (first - _released(t)).days <= FRESH[key],
            lambda t: style != "old" or t["year"] <= 1962,
            lambda t: service in t.get("services", {}),
            lambda t: set(genres) <= set(t["genres"]),
            lambda t: typ == "movie" or t["seasons"] <= seasons + 2,
        ]
        for n in range(len(wishes), -1, -1):
            fits = [t for t in hard if all(w(t) for w in wishes[:n])]
            if fits:
                break
        else:
            raise SystemExit(f"no title in the catalog can stand in for {title}")
        t = min(fits, key=lambda t: ((t.get("imdb") or 0) < 7, -(t.get("pop") or 0), t["id"]))
        self.anchor_ids.add(t["id"])
        self.by_key[key] = t
        self._add(t, style, genres[0], [per] * t["seasons"] if typ == "tv" else None)

    def final(self):
        return self.titles

    def last_week(self, titles):
        """The catalog as the check before found it: a few titles not added yet and a few since
        retired. Nothing is added to a real record."""
        r = random.Random(SEED + 7)
        added = set(r.sample(sorted(t["id"] for t in titles if t["id"] not in self.watched_ids), 16))
        return [json.loads(json.dumps(t)) for t in titles + self.retired if t["id"] not in added]


def _codes(t):
    return {e["code"] for es in (t.get("channels") or {}).values() for e in es}


def _channel_codes():
    import jw
    return jw.CHANNELS


# ---------------------------------------------------------------- the watching


def _ok(day):
    return START <= day <= END and not (BREAK[0] <= day <= BREAK[1])


def _past_break(day):
    return BREAK[1] + DAY if BREAK[0] <= day <= BREAK[1] else day


class Watching:
    """Five years of a household's plays: [(day, service, record, season, episode)]."""

    def __init__(self, rng, cat):
        self.rng, self.cat = rng, cat
        self.plays, self.seen = [], set()
        days = [START + i * DAY for i in range((END - START).days + 1)]
        self.days = [d for d in days if _ok(d)]
        self.weights = [YEAR_WEIGHT[d.year] for d in self.days]

    def add(self, day, code, t, s=None, e=None):
        key = (day, t["id"], s, e)
        if not _ok(day) or key in self.seen:
            return False
        self.seen.add(key)
        self.plays.append((day, code, t, s, e))
        self.cat.watched_ids.add(t["id"])
        if code not in t["services"] and t["services"] and not self.cat.real:     # a real record is left as it is
            t["services"][code] = f"https://example.com/watch/{code}/{t['id']}"
            t["services"] = {c: t["services"][c] for c in SERVICE_WEIGHT if c in t["services"]}
        return True

    def episodes(self, t):
        return [(s + 1, e + 1) for s, n in enumerate(self.cat.eps[t["id"]]) for e in range(n)]

    def run_through(self, t, code, start, eps, per_day=(1, 2), gap=(1, 4)):
        d, i = start, 0
        while i < len(eps) and d <= END:
            d = _past_break(d)
            n = self.rng.randint(*per_day)
            for s, e in eps[i:i + n]:
                self.add(d, code, t, s, e)
            i += n
            d += self.rng.randint(*gap) * DAY
        return d

    def replays(self, t, code, eps, n, lo, hi, per_day=(1, 3)):
        span = (hi - lo).days
        for _ in range(n):
            d = lo + self.rng.randint(0, span) * DAY
            for _ in range(self.rng.randint(*per_day)):
                s, e = self.rng.choice(eps)
                self.add(d, code, t, s, e)

    def random_day(self, after):
        for _ in range(200):
            d = self.rng.choices(self.days, self.weights)[0]
            if d >= after:
                return d
        return None

    def run(self):
        r, k = self.rng, self.cat.by_key
        D = datetime.date
        # The long favourite: six seasons over four years, then season one again.
        kor = self.episodes(k["korvane"])
        for s, start in enumerate([D(2022, 1, 10), D(2022, 6, 1), D(2023, 1, 15), D(2023, 10, 1), D(2024, 9, 1), D(2025, 9, 10)]):
            self.run_through(k["korvane"], "amp", start, kor[s * 10:(s + 1) * 10], (1, 2), (2, 6))
        self.run_through(k["korvane"], "amp", D(2025, 4, 5), kor[:10], (1, 2), (1, 3))
        # Netflix sci-fi, two seasons in one sitting each.
        hal = self.episodes(k["halcyon"])
        self.run_through(k["halcyon"], "nfx", D(2022, 3, 5), hal[:10], (2, 3), (1, 2))
        for i, ep in enumerate(hal[10:19]):
            self.add(D(2023, 2, 18), "nfx", k["halcyon"], *ep)
        self.add(D(2023, 2, 19), "nfx", k["halcyon"], *hal[19])
        self.run_through(k["halcyon"], "nfx", D(2024, 2, 10), hal[20:30], (1, 3), (1, 3))
        for ep in hal[30:38]:
            self.add(D(2025, 3, 15), "nfx", k["halcyon"], *ep)
        for ep in hal[38:]:
            self.add(D(2025, 3, 16), "nfx", k["halcyon"], *ep)
        # Watched within a day of release.
        qs = self.episodes(k["quillmar"])
        self.add(D(2026, 10, 3), "nfx", k["quillmar"], *qs[0])
        self.add(D(2026, 10, 3), "nfx", k["quillmar"], *qs[1])
        self.run_through(k["quillmar"], "nfx", D(2026, 10, 9), qs[2:], (1, 2), (3, 6))
        self.add(D(2025, 11, 16), "amp", k["vell"])
        # The comfort sitcom, start to finish, then old episodes on repeat.
        gor = self.episodes(k["gorsewick"])
        self.run_through(k["gorsewick"], "hlu", D(2022, 2, 4), gor, (1, 3), (3, 9))
        self.replays(k["gorsewick"], "hlu", gor, 45, D(2024, 7, 1), D(2026, 11, 30), (1, 2))
        self.run_through(k["saltmarsh"], "hlu", D(2023, 9, 9), self.episodes(k["saltmarsh"]), (1, 2), (2, 7))
        hart = self.episodes(k["hartwell"])
        for s, start in enumerate([D(2022, 10, 2), D(2024, 1, 7), D(2025, 10, 5)]):
            self.run_through(k["hartwell"], "amp", start, hart[s * 8:(s + 1) * 8], (1, 1), (6, 8))
        # A small person arrives in early 2023: cartoons, over and over.
        tum = self.episodes(k["tumblebun"])
        self.run_through(k["tumblebun"], "amp", D(2023, 3, 4), tum, (2, 4), (2, 5))
        self.replays(k["tumblebun"], "amp", tum, 80, D(2023, 10, 1), D(2026, 12, 5), (1, 3))
        for d in (D(2023, 6, 24), D(2023, 6, 28), D(2023, 6, 30)):       # just before the summer away
            self.add(d, "amp", k["tumblebun"], *r.choice(tum))
        wob = self.episodes(k["wobble"])
        self.run_through(k["wobble"], "nfx", D(2024, 5, 4), wob, (1, 3), (2, 6))
        self.replays(k["wobble"], "nfx", wob, 22, D(2025, 3, 1), D(2026, 12, 1), (1, 2))
        for d in (D(2023, 4, 15), D(2023, 11, 24), D(2024, 6, 1), D(2025, 2, 9), D(2026, 8, 22)):
            self.add(d, "nfx", k["pip"])
        for d in (D(2022, 12, 20), D(2023, 12, 22), D(2024, 12, 23), D(2025, 12, 21)):
            self.add(d, "amp", k["brindle"])
        for d in (D(2022, 5, 8), D(2024, 4, 14), D(2026, 6, 7)):
            self.add(d, "amp", k["calloway"])
        for d in (D(2023, 3, 19), D(2025, 5, 25)):
            self.add(d, "amp", k["dellmore"])

        # Everything else, from the generated titles.
        fill = [t for t in self.cat.titles if t["id"] not in self.cat.anchor_ids and t["services"]
                and t["id"] not in self.cat.unseen and self.cat.watchable(t)]
        r.shuffle(fill)
        kids_from = D(2023, 3, 1)
        shows = [t for t in fill if t["type"] == "tv"]
        films = [t for t in fill if t["type"] == "movie"]
        taste = {"crm": 5, "trl": 4, "scf": 5, "fnt": 2, "cmy": 4, "drm": 3, "hst": 3, "rma": 1, "ani": 3, "fml": 3,
                 "doc": 2, "rly": 2, "hrr": 1, "act": 1, "war": 1, "wsn": 3, "msc": 1, "spt": 1}
        shows.sort(key=lambda t: -taste.get(self.cat.lead(t), 1) * r.random())
        films.sort(key=lambda t: -taste.get(self.cat.lead(t), 1) * r.random())

        def when(t):
            first = max(_released(t) + 30 * DAY, START)
            if self.cat.lead(t) in ("ani", "fml"):
                first = max(first, kids_from)
            return self.random_day(first)

        def code(t):
            on = [c for c in WATCHED_ON if c in t["services"]]
            return on[0] if on else r.choice(WATCHED_ON)

        followed = sampled = 0
        for t in shows:
            d = when(t)
            if d is None:
                continue
            eps = self.episodes(t)
            if followed < 52:
                n = min(len(eps), r.choice([4, 6, 8, 10, 12, 14, 18, 22, 26, 30, 36]))
                self.run_through(t, code(t), d, eps[:n], (1, 3), (1, 5))
                followed += 1
            elif sampled < 32:
                self.add(d, code(t), t, *eps[0])
                sampled += 1
        seen_films = 0
        for t in films:
            if seen_films >= 110:
                break
            d = when(t)
            if d is None:
                continue
            c = code(t)
            self.add(d, c, t)
            seen_films += 1
            if r.random() < 0.12:             # a film seen again, now and then
                for _ in range(r.randint(1, 2)):
                    again = self.random_day(d + 20 * DAY)
                    if again:
                        self.add(again, c, t)

        # Streaks: something every day for a couple of weeks.
        for lo, hi in STREAKS:
            d = lo
            while d <= hi:
                if not any(p[0] == d for p in self.plays):
                    pick, c, eps = ((k["tumblebun"], "amp", tum) if d >= kids_from and r.random() < 0.5
                                    else (k["gorsewick"], "hlu", gor))
                    for _ in range(50):
                        if self.add(d, c, pick, *r.choice(eps)):
                            break
                d += DAY
        self.plays.sort(key=lambda p: (p[0], p[2]["id"], p[3] or 0, p[4] or 0))
        return self.plays


# ---------------------------------------------------------------- the exports


def episode_name(t, s, e):
    """The same invented name every time this episode is asked for."""
    r = random.Random(f"{t['id']}/{s}")
    names, used = [], set()
    while len(names) < e:
        n = r.choice([f"The {r.choice(NOUNS)}", f"{r.choice(ADJ)} {r.choice(NOUNS)}", f"{r.choice(FIRST)}",
                      f"{r.choice(FIRST)} and the {r.choice(NOUNS)}", f"A {r.choice(ADJ)} Night",
                      f"The {r.choice(ADJ)} {r.choice(NOUNS)}"])
        if n not in used:
            used.add(n)
            names.append(n)
    return names[e - 1]


def _csv(rows, header=None, quote=csv.QUOTE_MINIMAL):
    buf = io.StringIO()
    w = csv.writer(buf, quoting=quote, lineterminator="\n")
    if header:
        w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def exports(plays):
    """Each service's export file, in the shape that service hands out, newest play first."""
    prime, netflix, hulu = [], [], []
    for day, code, t, s, e in sorted(plays, key=lambda p: p[0], reverse=True):
        title = t["title"]
        if code == "amp":
            prime.append((day, [day.isoformat(), "Movie", title, ""] if t["type"] == "movie"
                          else [day.isoformat(), "Series", f"{title} Season {s}", f"Episode {e}: {episode_name(t, s, e)}"]))
        elif code == "nfx":
            stamp = f"{day.month}/{day.day}/{day.year % 100:02d}"
            netflix.append([title if t["type"] == "movie" else f"{title}: Season {s}: {episode_name(t, s, e)}", stamp])
        else:
            r = random.Random(f"{t['id']}{day}{s}{e}")
            stamp = f"{day.isoformat()} {r.randint(17, 23):02d}:{r.randint(0, 59):02d}"
            hulu.append(["", "", title, stamp] if t["type"] == "movie" else [title, s, episode_name(t, s, e), stamp])
    cut = datetime.date(2025, 5, 31)
    return {
        "amp_early": _csv([row for day, row in prime if day <= cut], quote=csv.QUOTE_ALL),
        "amp": _csv([row for _, row in prime], quote=csv.QUOTE_ALL),
        "nfx": _csv(netflix, ["Title", "Date"], csv.QUOTE_ALL),
        "hlu": _csv(hulu, ["Series Name", "Season", "Episode Name", "Last Played At"]),
    }


# ---------------------------------------------------------------- the styles and the marks

STYLES = [
    ("detectives", "Rain-coat detectives", "Slow cases, wet towns, one detective a season."),
    ("space", "Quiet space", "Ships, signals, long silences. Seasons in one sitting."),
    ("sitcoms", "Pub sitcoms on repeat", "Small rooms, regulars, the same jokes twice."),
    ("kids", "For the small one", "Bright, short, watched forty times."),
    ("period", "Wills and letters", "Inheritances, a house with a name, Sunday nights."),
    ("old", "Dust and black-and-white", "Westerns and noir before 1975. Sunday afternoons."),
]
# Add-on channels in the demo: real channel codes from jw.CHANNELS, so their names render, on
# invented titles. Which channel a title gets goes by its first genre.
DEMO_CHANNELS = {"abb": ("crm", "trl"), "acr": ("drm", "hst", "rma"), "asd": ("hrr",), "saz": ("scf", "act", "cmy")}
CHANNEL_ONLY = 2      # unwatched titles per channel that only that channel carries
CHANNEL_SHARE = 0.12  # of the other titles, this share is on a channel as well


def add_channels(titles, cat, jw):
    """Put some titles on the demo's channels, after the plays are made (so what was watched is
    unchanged), with a random generator of its own (so the rest of the build is too). A few
    unwatched titles become channel-only: no service includes them and no store sells them."""
    r = random.Random(SEED + 19)
    for t in titles:
        t["channels"] = {}
    ordered = sorted(titles, key=lambda t: t["id"])
    taken = set()
    for code, genres in DEMO_CHANNELS.items():
        pool = [t for t in ordered if t["genres"][0] in genres and t["id"] not in cat.watched_ids
                and not t["id"].startswith(ANCHOR_IDS) and t["id"] not in taken
                and len(t["services"]) == 1 and list(t["services"])[0] in ("amp", "nfx", "hlu")]
        pool.sort(key=_strength)
        for t in (pool[2:] if len(pool) >= 2 + CHANNEL_ONLY else pool)[:CHANNEL_ONLY]:
            t["services"], t["extra"] = {}, {}
            _put_on(t, code, jw)
            taken.add(t["id"])
    for t in ordered:
        if t["id"] in taken or r.random() >= CHANNEL_SHARE:
            continue
        fits = [c for c, genres in DEMO_CHANNELS.items() if t["genres"][0] in genres]
        _put_on(t, r.choice(fits or list(DEMO_CHANNELS)), jw)


def _put_on(t, code, jw):
    t["channels"] = jw.channel_offers(dict({e["code"]: e["url"] for es in t["channels"].values() for e in es},
                                           **{code: f"https://example.com/channel/{code}/{t['id']}"}))


# How many included picks each style gets, and how many that cost extra.
PICKS = {"detectives": (12, 2), "space": (11, 1), "sitcoms": (9, 0), "kids": (10, 1), "period": (9, 0), "old": (7, 2)}
NOTES = {
    "detectives": ["{w}'s pace, a new town.", "If {w} held you, this holds longer.", "Same rain as {w}.",
                   "A colder case than {w}."],
    "space": ["Closest thing to {w}.", "{w}'s quiet, a bigger ship.", "For after {w}.", "One sitting, like {w}."],
    "sitcoms": ["Next door to {w}.", "Background telly, like {w}.", "Same warmth as {w}."],
    "kids": ["Short, like {w}.", "Between rounds of {w}.", "{w} fans' next one."],
    "period": ["Another will to read after {w}.", "{w}'s Sundays.", "Letters and lies, like {w}."],
    "old": ["Sunday afternoon, after {w}.", "From {w}'s shelf.", "Black-and-white, like {w}."],
}


def _strength(t):
    """Strongest first: the score, trusted more the more people voted."""
    return (-(t["imdb"] or 0) * math.log10(t["votes"] or 10), t["id"])


def _style_of(t, cat):
    if cat.real:
        return cat.style_of.get(t["id"])
    if t["type"] == "movie" and (t.get("year") or 9999) < 1975 and t["genres"][0] in ("crm", "trl", "wsn"):
        return "old"
    return cat.style_of.get(t["id"]) or next((s for s, gs in STYLE_GENRES.items() if t["genres"][0] in gs), None)


def make_episodes(cat, hist, plays):
    """episodes.json as scripts/episodes.py keeps it, for the watched series: the episodes a
    season are the invented ones, so a series stopped part-way shows as unfinished. Two series
    were never asked and one came back empty, as some do from the real source. Every followed
    series stops part-way through a season, so for four of them that stopped before their last
    season, the season they stopped in is listed as ending where they stopped: they read as a
    season finished and the next ones never started."""
    shows = sorted({r["meta"]["id"] for r in hist if r["type"] == "tv" and r.get("meta")})
    seen = {}
    for _, _, t, s, e in plays:
        if s:
            seen.setdefault(t["id"], {}).setdefault(s, set()).add(e)
    r = random.Random(SEED + 23)
    skipped = set(r.sample(shows, 3))
    empty = sorted(skipped)[0]
    eps = {tid: list(cat.eps[tid]) for tid in shows}
    stopped = []
    for tid in shows:
        last = max(seen.get(tid) or {0: ()})
        if tid not in skipped and 0 < last < len(eps[tid]) and len(seen[tid][last]) < eps[tid][last - 1]:
            stopped.append(tid)
    for tid in r.sample(stopped, min(4, len(stopped))):
        last = max(seen[tid])
        eps[tid][last - 1] = len(seen[tid][last])
    at = REFRESHED[:10]
    out = {}
    for tid in shows:
        if tid == empty:
            out[tid] = {"at": at, "seasons": {}}
        elif tid not in skipped:
            out[tid] = {"at": at, "seasons": {str(i + 1): n for i, n in enumerate(eps[tid])}}
    return out


def make_styles(cat, titles, hist, history):
    """The styles as the agent would write them for this household: picks are unwatched titles of
    the style, strongest first, each with a short note tied to something watched."""
    key_of = {t["id"]: f"{t['type']}:{history.norm(t['title'])}" for t in titles}
    watched = {key_of[t["id"]]: t for t in titles if key_of[t["id"]] in hist}
    by_style = {s: [] for s, _, _ in STYLES}
    for key, t in watched.items():
        s = _style_of(t, cat)
        if s:
            by_style[s].append(key)
    out = []
    for sid, name, read in STYLES:
        keys = sorted(by_style[sid], key=lambda k: (-hist[k]["plays"], k))
        top = [watched[k] for k in keys[:4]]
        pool = [t for t in titles if key_of[t["id"]] not in hist and _style_of(t, cat) == sid
                and t["id"] not in cat.watched_ids and (t.get("votes") or 0) >= 1500]
        pool.sort(key=_strength)
        inc_n, extra_n = PICKS[sid]
        inc = [t for t in pool if t["services"]][:inc_n]
        extra = [t for t in pool if not t["services"] and t["extra"]][:extra_n]
        channel = [t for t in pool if not t["services"] and not t["extra"] and t.get("channels")][:1]
        if len(inc) + len(extra) < 8:
            raise SystemExit(f"style {sid}: only {len(inc) + len(extra)} titles to pick from")
        picks = []
        for i, t in enumerate(inc + extra + channel):
            shared = [(w, p) for w in top for p in (t.get("cast") or [])[:3] if p in (w.get("cast") or [])]
            if shared and i % 2 == 0:
                note = f"{shared[0][1]}, from {shared[0][0]['title']}."
            else:
                note = NOTES[sid][i % len(NOTES[sid])].format(w=top[i % len(top)]["title"])
            pick = {"id": t["id"], "title": t["title"], "note": note}
            if not t["services"]:
                pick["src"] = "extra" if t["extra"] else "channel"
            picks.append(pick)
        out.append({"id": sid, "name": name, "read": read, "picks": picks, "watched": keys})
    return out


def make_feedback(cat, titles, hist, styles):
    """A few marks made in the app: liked, seen with a day, seen with no day, and not for us."""
    picked = {p["id"] for s in styles for p in s["picks"]}
    free = [t for t in titles if t["id"] not in picked and t["id"] not in cat.watched_ids and t["services"]
            and (t.get("votes") or 0) >= 1000]
    free.sort(key=lambda t: t["id"])
    r = random.Random(SEED + 3)
    a, b, c, d, e, f = r.sample(free, 6)
    return {a["id"]: "liked", b["id"]: "liked", c["id"]: {"verdict": "seen", "date": "2026-11-02"},
            d["id"]: "seen", e["id"]: "nope", f["id"]: "nope"}


# ---------------------------------------------------------------- posters

LOOK = {  # genre -> (hue, saturation, light, dark)
    "crm": (212, .35, .34, .10), "trl": (258, .30, .36, .09), "scf": (222, .55, .40, .07), "fnt": (276, .45, .44, .12),
    "cmy": (32, .85, .62, .45), "ani": (168, .60, .70, .52), "fml": (48, .85, .70, .55), "drm": (352, .45, .38, .14),
    "hst": (30, .40, .42, .16), "rma": (340, .55, .66, .44), "war": (80, .22, .38, .14), "wsn": (24, .65, .56, .24),
    "hrr": (0, .55, .22, .04), "doc": (140, .22, .42, .16), "act": (12, .75, .50, .18), "rly": (52, .90, .62, .48),
    "msc": (300, .55, .50, .20), "spt": (200, .70, .48, .20),
}
FONTS = {  # kind -> (font, weight, case, where the title sits, average glyph width per unit of size)
    "noir": ("Georgia, 'Times New Roman', serif", "700", "uppercase", "end", .80),
    "space": ("'Helvetica Neue', Helvetica, Arial, sans-serif", "300", "uppercase", "start", .74),
    "warm": ("'Arial Black', 'Helvetica Neue', Arial, sans-serif", "900", "none", "middle", .74),
    "kids": ("'Arial Rounded MT Bold', 'Trebuchet MS', Arial, sans-serif", "700", "none", "middle", .62),
    "period": ("Didot, Georgia, 'Times New Roman', serif", "400", "none", "middle", .54),
    "dust": ("Rockwell, 'Courier New', Georgia, serif", "700", "uppercase", "start", .82),
    "doc": ("'Helvetica Neue', Helvetica, Arial, sans-serif", "700", "none", "end", .60),
    "action": ("Impact, 'Arial Narrow', 'Helvetica Neue', sans-serif", "400", "uppercase", "end", .52),
}


def _hex(h, s, l):
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, max(0, min(1, l)), max(0, min(1, s)))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def _wrap(words, width):
    lines, line = [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > width:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return lines + [line]


def poster_svg(t, rng):
    """A 2:3 poster: a two-colour gradient and a motif chosen by genre, the title set large."""
    genre = t["genres"][0]
    hue, sat, light, dark = LOOK.get(genre, (200, .3, .4, .15))
    kind = GENRE.get(genre, (0, 0, "doc"))[2]
    old = t["type"] == "movie" and (t.get("year") or 2000) < 1968
    if old:
        sat = 0.08 if kind != "dust" else 0.30
    hue += rng.uniform(-14, 14)
    top, bottom = _hex(hue, sat, light), _hex(hue + rng.uniform(-35, 35), sat * 0.9, dark)
    shift = 180 if kind in ("kids", "warm") else rng.choice([25, 60, 150, 200]) if kind == "space" else 25
    accent = _hex(hue + shift, min(1, sat + .2), .72 if kind != "noir" else .80)
    ink = "#1b1b1f" if kind in ("kids", "warm") and light > 0.6 else "#f6f3ee"
    angle = rng.choice([0, 15, 30, 60, 90]) if kind not in ("space", "dust") else 90
    font, weight, case, place, per = FONTS[kind]
    tid = t["id"]
    art = []
    if kind == "noir":
        x = rng.randint(40, 160)
        art.append(f'<polygon points="{x},0 {x + 46},0 {x - 90},300 {x - 180},300" fill="{accent}" opacity=".16"/>')
        art.append('<rect width="200" height="300" fill="url(#v' + tid + ')"/>')
    elif kind == "space":
        cx, cy, rr = rng.randint(40, 170), rng.randint(160, 215), rng.randint(46, 84)
        art.append(f'<circle cx="{cx}" cy="{cy}" r="{rr}" fill="{accent}" opacity=".85"/>')
        art.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rr + 30}" ry="{rr // 5}" fill="none" stroke="{ink}" '
                   f'stroke-width="1.2" opacity=".55" transform="rotate(-18 {cx} {cy})"/>')
        for _ in range(26):
            art.append(f'<circle cx="{rng.randint(0, 200)}" cy="{rng.randint(0, 300)}" r="{rng.choice([.6, .8, 1.1])}" fill="#fff" opacity=".7"/>')
    elif kind == "warm":
        for _ in range(7):
            art.append(f'<circle cx="{rng.randint(-20, 220)}" cy="{rng.randint(-20, 200)}" r="{rng.randint(14, 44)}" fill="{accent}" opacity=".35"/>')
    elif kind == "kids":
        for i in range(5):
            art.append(f'<circle cx="{rng.randint(10, 190)}" cy="{rng.randint(170, 300)}" r="{rng.randint(28, 60)}" '
                       f'fill="{_hex(hue + 60 * i, .7, .6)}" opacity=".75"/>')
    elif kind == "period":
        art.append(f'<rect x="10" y="10" width="180" height="280" fill="none" stroke="{accent}" stroke-width="1.5" opacity=".8"/>')
        art.append(f'<rect x="15" y="15" width="170" height="270" fill="none" stroke="{accent}" stroke-width=".6" opacity=".8"/>')
        art.append(f'<path d="M80 64 Q100 48 120 64 Q100 80 80 64 Z" fill="{accent}" opacity=".8"/>')
    elif kind == "dust":
        sy = rng.randint(196, 224)
        art.append(f'<circle cx="{rng.randint(60, 140)}" cy="{sy}" r="{rng.randint(34, 52)}" fill="{accent}" opacity=".9"/>')
        art.append(f'<rect x="0" y="{sy + 8}" width="200" height="{300 - sy}" fill="{bottom}"/>')
        art.append(f'<line x1="0" y1="{sy + 8}" x2="200" y2="{sy + 8}" stroke="{ink}" stroke-width="1" opacity=".5"/>')
    elif kind == "doc":
        for i in range(1, 8):
            art.append(f'<line x1="{25 * i}" y1="0" x2="{25 * i}" y2="300" stroke="{ink}" stroke-width=".4" opacity=".18"/>')
        for i in range(1, 12):
            art.append(f'<line x1="0" y1="{25 * i}" x2="200" y2="{25 * i}" stroke="{ink}" stroke-width=".4" opacity=".18"/>')
    else:  # action
        for i in range(3):
            y = rng.randint(30, 260)
            art.append(f'<polygon points="0,{y} 200,{y - 70} 200,{y - 52} 0,{y + 18}" fill="{accent}" opacity=".28"/>')

    title = t["title"].upper() if case == "uppercase" else t["title"]
    words = title.split()
    size = 38 if kind in ("warm", "kids", "action") else 34
    while True:
        width = max(4, int(168 / (size * per)))
        lines = _wrap(words, width)
        if (len(lines) <= 4 and max(len(w) for w in words) <= width) or size <= 17:
            break
        size -= 1
    lh = size * 1.08
    block = lh * len(lines)
    if place == "start":
        y0, anchor, x = 34 + size * 0.8, "start", 16
    elif place == "middle":
        y0, anchor, x = 150 - block / 2 + size * 0.8 - (40 if kind == "kids" else 0), "middle", 100
    else:
        y0, anchor, x = 262 - block + size * 0.8, "start", 16
    spacing = ' letter-spacing="1.5"' if kind == "space" else ""
    style = ' font-style="italic"' if kind == "period" else ""
    def fit(line):  # a word too long for any line at the smallest size is squeezed to the width
        return ' textLength="168" lengthAdjust="spacingAndGlyphs"' if len(line) * size * per > 168 else ""
    text = "".join(f'<tspan x="{x}" y="{y0 + i * lh:.1f}"{fit(line)}>{escape(line)}</tspan>' for i, line in enumerate(lines))
    label = f"{t.get('year') or ''} · {'SERIES' if t['type'] == 'tv' else 'FILM'}"
    ly = 22 if place in ("end", "middle") else 286
    lx, la = (100, "middle") if place == "middle" else (16, "start")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 300" width="200" height="300">'
        f'<defs><linearGradient id="g{tid}" gradientTransform="rotate({angle} .5 .5)">'
        f'<stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient>'
        f'<radialGradient id="v{tid}" cx=".5" cy=".45" r=".75"><stop offset=".55" stop-color="#000" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="#000" stop-opacity=".55"/></radialGradient></defs>'
        f'<rect width="200" height="300" fill="url(#g{tid})"/>' + "".join(art) +
        f'<text font-family="{escape(font)}" font-weight="{weight}" font-size="{size}" fill="{ink}" '
        f'text-anchor="{anchor}"{spacing}{style}>{text}</text>'
        f'<text x="{lx}" y="{ly}" font-family="\'Helvetica Neue\', Helvetica, Arial, sans-serif" font-size="11" '
        f'font-weight="600" letter-spacing="2" fill="{ink}" opacity=".8" text-anchor="{la}">{label}</text></svg>'
    )


def _write_posters(folder, titles):
    folder.mkdir(parents=True, exist_ok=True)
    for t in sorted(titles, key=lambda t: t["id"]):
        (folder / f"{t['id']}.svg").write_text(poster_svg(t, random.Random(f"poster/{t['id']}")))


# ---------------------------------------------------------------- command line


def main(argv):
    args = list(argv)
    catalog = None
    if "--catalog" in args:
        i = args.index("--catalog")
        if i + 1 >= len(args):
            print("--catalog needs a path", file=sys.stderr)
            return 2
        catalog = args[i + 1]
        del args[i:i + 2]
    if args[:1] == ["--stage"]:
        _stage(pathlib.Path(args[1]).resolve(), catalog)
        return 0
    if "--real" in args:
        args.remove("--real")
        catalog = catalog or CATALOG
    folder = pathlib.Path(args[0]) if args else DEFAULT
    try:
        s = build(folder, catalog)
    except NoCatalog as e:
        print(e, file=sys.stderr)
        return 1
    mode = f"real titles from {catalog}" if s["mode"] == "real" else "invented titles"
    print(f"demo household ({mode}) in {s['folder']}: {s['titles']} titles ({s['films']} films, {s['series']} series), "
          f"{s['plays']} plays ({', '.join(f'{c} {n}' for c, n in s['plays_by_service'].items())}), "
          f"{s['styles']} styles, {s['picks']} picks ({s['extra_picks']} cost extra, {s['channel_picks']} on a channel), "
          f"{s['channel_titles']} titles on a channel, heap of {s['heap']}, "
          f"{s['marks']} marks, episode counts for {s['episode_counts']} series")
    print("serve it: python3 serve.py --demo")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
