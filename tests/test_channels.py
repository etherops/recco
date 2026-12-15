"""Add-on subscription channels (jw.CHANNELS): a title a Prime Video or Apple TV channel carries.

Run with: python3 -m unittest discover tests. The network is faked throughout; every test drives
the real scripts.
"""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import candidates  # noqa: E402
import channels  # noqa: E402
import episodes  # noqa: E402
import fetch_catalog  # noqa: E402
import jw  # noqa: E402
import recommend  # noqa: E402
import refresh  # noqa: E402
import serve  # noqa: E402
import stats  # noqa: E402

# Real channel codes from the table, so names come from it.
STARZ, SHUDDER, BRITBOX, APPLE_STARZ = "saz", "asd", "abb", "szt"


def on(*codes):
    """A record's `channels` for these channel codes, built by the real jw.channel_offers."""
    return jw.channel_offers({c: f"https://c/{c}" for c in codes})


def rec(tid, title, year=2020, services=None, extra=None, chans=(), typ="movie", **more):
    r = {"id": tid, "type": typ, "title": title, "year": year, "genres": ["crm"], "rating": "",
         "services": services or {}, "extra": extra or {}, "channels": on(*chans),
         "directors": [], "cast": [], "desc": ""}
    r.update(more)
    return r


def offer(kind, code, url="https://x/1", price=None):
    return {"monetizationType": kind, "retailPriceValue": price, "standardWebURL": url, "package": {"shortName": code}}


class Table(unittest.TestCase):
    def test_the_table_is_well_formed(self):
        self.assertGreater(len(jw.CHANNELS), 20)
        for code, c in jw.CHANNELS.items():
            self.assertIn(c["parent"], ("amp", "atp"), code)
            self.assertTrue(c["name"] and not c["name"].lower().endswith(("amazon channel", "apple tv channel")), c)
            self.assertNotIn(code, set(jw.SERVICES) | set(jw.STORES) | set(jw.OFFER_ALIASES))
        self.assertEqual((jw.CHANNELS[STARZ]["name"], jw.CHANNELS[APPLE_STARZ]["parent"]), ("Starz", "atp"))
        for code in jw.CHANNELS:  # their offers are asked for with every title
            self.assertIn(f'"{code}"', jw.NODE_FIELDS)

    def test_channels_py_recognises_channels_by_parent_or_by_name(self):
        packages = [
            {"shortName": "aaa", "clearName": "Alpha Amazon Channel", "monetizationTypes": ["FLATRATE"],
             "addonParent": {"shortName": "amp"}},
            {"shortName": "bbb", "clearName": "Beta Amazon channel ", "monetizationTypes": ["FLATRATE"], "addonParent": None},
            {"shortName": "ccc", "clearName": "Gamma Apple TV channel", "monetizationTypes": ["FLATRATE", "FREE"],
             "addonParent": None},
            {"shortName": "pva", "clearName": "Amazon Prime Video with Ads", "monetizationTypes": ["FLATRATE"],
             "addonParent": {"shortName": "amp"}},
            {"shortName": "ddd", "clearName": "Delta Free with Ads", "monetizationTypes": ["ADS"],
             "addonParent": {"shortName": "amp"}},
            {"shortName": "eee", "clearName": "Epsilon Roku Premium Channel", "monetizationTypes": ["FLATRATE"],
             "addonParent": {"shortName": "rkc"}},
            {"shortName": "fff", "clearName": "Tiny Amazon Channel", "monetizationTypes": ["FLATRATE"], "addonParent": None},
            {"shortName": "nfx", "clearName": "Netflix", "monetizationTypes": ["FLATRATE"], "addonParent": None},
        ]
        counts = {"aaa": 40, "bbb": 900, "ccc": 300, "pva": 30000, "ddd": 5, "eee": 500, "fff": channels.MIN_TITLES - 1}
        self.assertEqual(channels.table(packages, counts), {
            "bbb": {"parent": "amp", "name": "Beta"}, "aaa": {"parent": "amp", "name": "Alpha"},
            "ccc": {"parent": "atp", "name": "Gamma"}})


class Record(unittest.TestCase):
    def test_channel_offers_go_under_channels_and_never_under_services(self):
        node = {"id": "tm1", "objectType": "MOVIE", "content": {"title": "The Brindle Ledger"}, "offers": [
            offer("FLATRATE", STARZ, "https://a/starz"), offer("FLATRATE", SHUDDER, "https://a/shudder"),
            offer("FLATRATE", BRITBOX, "https://a/bb"), offer("FLATRATE", BRITBOX, "https://a/bb2"),
            offer("RENT", STARZ, "https://a/rent", 3.99), offer("FREE", APPLE_STARZ, "https://t/free"),
            offer("FLATRATE", APPLE_STARZ, "https://t/starz"), offer("FLATRATE", "nfx", "https://n/1"),
            offer("RENT", "amz", "https://a/r", 2.99)]}
        r = jw.slim(node)
        self.assertEqual(r["services"], {"nfx": "https://n/1"})
        self.assertEqual(r["extra"], {"amp": {"url": "https://a/r", "rent": 2.99}})
        self.assertEqual(r["channels"], {
            "amp": [{"code": BRITBOX, "name": "BritBox", "url": "https://a/bb"},
                    {"code": SHUDDER, "name": "Shudder", "url": "https://a/shudder"},
                    {"code": STARZ, "name": "Starz", "url": "https://a/starz"}],
            "atp": [{"code": APPLE_STARZ, "name": "Starz", "url": "https://t/starz"}]})

    def test_no_channel_offer_means_an_empty_channels(self):
        node = {"id": "tm2", "objectType": "SHOW", "content": {"title": "Quillmere"}, "offers": [offer("FLATRATE", "amp")]}
        r = jw.slim(node)
        self.assertEqual((r["services"], r["channels"]), ({"amp": "https://x/1"}, {}))


class Post(unittest.TestCase):
    def test_a_refusal_is_never_retried_and_every_request_is_counted(self):
        calls = []

        def refuse(*a, **k):
            calls.append(1)
            raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        start = jw.REQUESTS
        with mock.patch.object(jw, "OFFLINE", False), mock.patch.object(jw.urllib.request, "urlopen", refuse), \
                mock.patch.object(jw.time, "sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                jw.post({}, retries=4)
        self.assertEqual((len(calls), jw.REQUESTS - start), (1, 1))


def page(n, total, start=0, more=False):
    nodes = [{"node": {"id": f"tm{start + i}", "objectType": "MOVIE", "content": {"title": f"T{start + i}"},
                       "offers": [offer("FLATRATE", STARZ)]}} for i in range(n)]
    return {"totalCount": total, "edges": nodes, "pageInfo": {"endCursor": f"c{start + n}", "hasNextPage": more}}


class Paging(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(fetch_catalog, "PAUSE", 0)
        p.start()
        self.addCleanup(p.stop)

    def run_fetch(self, answer):
        with mock.patch.object(jw, "popular", side_effect=answer) as pop, contextlib.redirect_stdout(io.StringIO()):
            found = fetch_catalog.fetch_service(STARZ)
        return found, [c.args[0] for c in pop.call_args_list]

    def test_a_small_channel_is_one_query_paged_whole(self):
        def answer(flt, after=""):
            n = int(after[1:] or 0)
            return page(min(100, 250 - n), 250, n, more=n + 100 < 250)
        found, filters = self.run_fetch(answer)
        self.assertEqual(len(found), 250)
        self.assertEqual(len(filters), 3)
        self.assertEqual(filters[0], {"packages": [STARZ], "monetizationTypes": ["FLATRATE"]})
        self.assertTrue(found["tm0"]["channels"]["amp"][0]["code"] == STARZ)

    def test_a_big_channel_goes_by_type_then_by_year(self):
        def answer(flt, after=""):
            if "releaseYear" in flt:
                return page(1, 1, (1 if flt["objectTypes"] == ["MOVIE"] else 2) * 10000 + flt["releaseYear"]["min"])
            if flt.get("objectTypes") == ["SHOW"]:
                return page(10, 10, 9000)
            if flt.get("objectTypes") == ["MOVIE"]:
                return page(100, 2500, 5000, more=True)
            return page(100, 4000, 0, more=True)
        found, filters = self.run_fetch(answer)
        kinds = [("releaseYear" in f, tuple(f.get("objectTypes") or ())) for f in filters]
        self.assertEqual(kinds[:2], [(False, ()), (False, ("MOVIE",))])
        self.assertEqual(sum(1 for k in kinds if k == (True, ("MOVIE",))), len(fetch_catalog.BUCKETS))
        self.assertIn((False, ("SHOW",)), kinds)
        self.assertNotIn((True, ("SHOW",)), kinds)  # the shows fit in one query
        self.assertEqual(len(filters), 2 + len(fetch_catalog.BUCKETS) + 1)


class TempData(unittest.TestCase):
    """Every path the scripts touch points at a temp directory."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        for target, value in (
            (fetch_catalog, {"OUT": self.dir / "catalog.json", "PAUSE": 0}),
            (refresh, {"STYLES": self.dir / "styles.json", "LOCK": self.dir / "refresh.lock",
                       "REPORT": self.dir / "refresh.json", "LOG": self.dir / "refresh.log"}),
            (recommend, {"DATA": self.dir, "OUT": self.dir / "recs.json"}),
            (candidates, {"DATA": self.dir}),
            (episodes, {"HISTORY": self.dir / "history.json", "OUT": self.dir / "episodes.json"}),
        ):
            p = mock.patch.multiple(target, **value)
            p.start()
            self.addCleanup(p.stop)
        self.counts = mock.patch.object(jw, "episode_counts", return_value={}).start()
        self.addCleanup(mock.patch.stopall)

    def catalog(self, titles=None):
        if titles is not None:
            (self.dir / "catalog.json").write_text(json.dumps({"titles": titles, "fetched": {}}))
        return {t["id"]: t for t in json.loads((self.dir / "catalog.json").read_text())["titles"]}

    def download(self, codes, downloads):
        def fake(code):
            got = downloads[code]
            if isinstance(got, Exception):
                raise got
            return {r["id"]: r for r in got}
        with mock.patch.object(fetch_catalog, "fetch_service", side_effect=fake), \
                contextlib.redirect_stdout(io.StringIO()):
            return fetch_catalog.main(codes)


class ChannelLibrary(TempData):
    def test_channels_are_libraries_after_the_services_and_stores(self):
        n = len(jw.SERVICES) + len(jw.STORES)
        self.assertEqual(fetch_catalog.LIBRARIES[:n], list(jw.SERVICES) + list(jw.STORES))
        self.assertEqual(fetch_catalog.LIBRARIES[n:], list(jw.CHANNELS))
        self.assertEqual(fetch_catalog.library_name(STARZ), "Starz channel on Prime")
        self.assertEqual(fetch_catalog.library_name(APPLE_STARZ), "Starz channel on Apple TV+")
        t = rec("a", "A", services={"amp": "u"}, chans=(STARZ,))
        self.assertTrue(fetch_catalog.in_library(t, STARZ))
        self.assertFalse(fetch_catalog.in_library(t, SHUDDER))
        self.assertFalse(fetch_catalog.in_library(t, APPLE_STARZ))
        self.assertEqual(fetch_catalog.libraries_of(dict(t, extra={"amp": {"url": "u"}})), {"amp", "amz", STARZ})

    def test_a_download_merges_retires_and_drops(self):
        self.catalog([
            rec("keep", "Keep", chans=(STARZ,)), rec("keep2", "Keep 2", chans=(STARZ,)), rec("keep3", "Keep 3", chans=(STARZ,)),
            rec("left", "Left", chans=(STARZ,)),                              # gone from Starz, nowhere else
            rec("both", "Both", chans=(STARZ, SHUDDER)),                      # gone from Starz, still on Shudder
            rec("incl", "Included", services={"nfx": "u"}, chans=(STARZ,)),  # gone from Starz, still on Netflix
            rec("apple", "Apple", chans=(APPLE_STARZ,)),                      # another parent's channel: untouched
        ])
        done = self.download([STARZ], {STARZ: [rec(k, k, chans=(STARZ,)) for k in ("keep", "keep2", "keep3")]
                                       + [rec("new", "New", 2026, chans=(STARZ,))]})
        self.assertEqual(done, [STARZ])
        cat = self.catalog()
        self.assertEqual(set(cat), {"keep", "keep2", "keep3", "both", "incl", "apple", "new"})
        self.assertEqual(cat["both"]["channels"], on(SHUDDER))
        self.assertEqual((cat["incl"]["services"], cat["incl"]["channels"]), ({"nfx": "u"}, {}))
        self.assertEqual(cat["apple"]["channels"], on(APPLE_STARZ))
        runs = fetch_catalog.runs()
        self.assertEqual((runs[STARZ]["titles"], runs[STARZ]["added"], runs[STARZ]["retired"]), (4, 1, 3))
        # the three kept, both (Shudder) and new are on a Prime channel; apple is on an Apple TV one
        self.assertEqual(runs["amp:channels"]["titles"], 5)
        self.assertNotIn("atp:channels", runs)

    def test_a_channel_that_comes_back_far_smaller_is_not_believed(self):
        self.catalog([rec(f"t{i}", f"T{i}", chans=(STARZ,)) for i in range(10)])
        with self.assertRaises(fetch_catalog.FetchError):
            self.download([STARZ], {STARZ: [rec("t0", "T0", chans=(STARZ,))]})
        self.assertEqual(len(self.catalog()), 10)
        self.assertEqual(fetch_catalog.runs(), {})

    def test_a_channel_with_nothing_is_an_error(self):
        self.catalog([])
        with self.assertRaises(fetch_catalog.FetchError):
            self.download([STARZ], {STARZ: [rec("x", "X", services={"nfx": "u"})]})


class Refresh(TempData):
    def setUp(self):
        super().setUp()
        self.rebuild = mock.patch.object(recommend, "main").start()
        self.lookup = mock.patch.object(jw, "title", return_value=None).start()

    def run_refresh(self, codes, downloads, cost=0):
        def fake(code):
            for _ in range(cost):
                jw.count()      # the real counter, so the real ceiling applies
            return {r["id"]: r for r in downloads[code]}
        with mock.patch.object(fetch_catalog, "fetch_service", side_effect=fake), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = refresh.main(codes)
        return status, json.loads((self.dir / "refresh.json").read_text())

    def test_a_channel_is_reported_like_any_library(self):
        self.catalog([rec("a", "A", chans=(STARZ,)), rec("b", "B", 1999, chans=(STARZ,))])
        status, report = self.run_refresh([STARZ], {STARZ: [rec("a", "A", chans=(STARZ,)), rec("c", "C", 2026, chans=(STARZ,))]})
        self.assertEqual(status, 0)
        d = report["libraries"][STARZ]
        self.assertEqual((d["name"], d["added_titles"], d["retired_titles"]), ("Starz channel on Prime", ["C (2026)"], ["B (1999)"]))
        self.assertIn(f"{STARZ} +1/-1", (self.dir / "refresh.log").read_text())
        self.assertEqual(report["channels_waiting"], [])

    def test_a_pick_still_on_a_channel_is_not_looked_up_or_gone(self):
        self.catalog([rec("p", "P", chans=(SHUDDER,)), rec("a", "A", chans=(STARZ,))])
        (self.dir / "styles.json").write_text(json.dumps(
            [{"id": "s1", "name": "Style", "read": "", "picks": [{"id": "p", "title": "P", "note": ""}]}]))
        status, report = self.run_refresh([STARZ], {STARZ: [rec("a", "A", chans=(STARZ,))]})
        self.assertEqual(status, 0)
        self.lookup.assert_not_called()
        self.assertEqual((report["picks_rescued"], report["picks_gone"]), ([], []))
        self.assertTrue(refresh.offered(rec("x", "X", chans=(STARZ,))))
        self.assertFalse(refresh.offered(rec("x", "X")))

    def test_channels_beyond_the_budget_wait_for_the_next_run(self):
        self.catalog([rec(c, c, chans=(c,)) for c in (STARZ, SHUDDER, BRITBOX)])
        downloads = {c: [rec(c, c, chans=(c,))] for c in (STARZ, SHUDDER, BRITBOX)}
        start = jw.REQUESTS
        with mock.patch.object(refresh, "CHANNEL_BUDGET", 10):
            status, report = self.run_refresh([STARZ, SHUDDER, BRITBOX], downloads, cost=6)
        self.assertEqual(status, 0)
        # Starz takes 6 of the 10. Shudder is cut off at the limit with nothing of it kept, and
        # BritBox is not started: never more than the budget.
        self.assertEqual(jw.REQUESTS - start, 10)
        self.assertEqual(list(report["libraries"]), [STARZ])
        self.assertEqual(report["channels_waiting"], [SHUDDER, BRITBOX])
        self.assertTrue(report["ok"])
        self.assertIn("channels waiting 2", (self.dir / "refresh.log").read_text())
        self.assertIsNone(jw.CEILING)
        self.assertNotIn(SHUDDER, fetch_catalog.runs())

    def test_a_channel_too_big_for_what_is_left_is_not_started(self):
        self.catalog([rec(c, c, chans=(c,)) for c in (STARZ, SHUDDER, BRITBOX)])
        downloads = {c: [rec(c, c, chans=(c,))] for c in (STARZ, SHUDDER, BRITBOX)}
        # Shudder held 900 titles at its last check: ten requests, more than the four left after Starz.
        fetch_catalog.runs_path().write_text(json.dumps({SHUDDER: {"at": "2026-11-01T04:15:00", "titles": 900}}))
        start = jw.REQUESTS
        with mock.patch.object(refresh, "CHANNEL_BUDGET", 10):
            status, report = self.run_refresh([STARZ, SHUDDER, BRITBOX], downloads, cost=3)
        self.assertEqual(status, 0)
        self.assertEqual(jw.REQUESTS - start, 6)
        self.assertEqual(list(report["libraries"]), [STARZ, BRITBOX])
        self.assertEqual(report["channels_waiting"], [SHUDDER])

    def test_the_ceiling_refuses_a_request_before_it_is_sent(self):
        with mock.patch.object(jw, "CEILING", jw.REQUESTS), mock.patch.object(jw.urllib.request, "urlopen") as sent, \
                mock.patch.object(jw, "OFFLINE", False):
            start = jw.REQUESTS
            with self.assertRaises(jw.OverBudget):
                jw.post({"country": "US"})
        sent.assert_not_called()
        self.assertEqual(jw.REQUESTS, start)

    def test_a_scheduled_run_takes_the_channels_checked_longest_ago_first(self):
        self.catalog([])
        first, second = list(jw.CHANNELS)[:2]
        fetch_catalog.runs_path().write_text(json.dumps({first: {"at": "2026-12-01T04:15:00"},
                                                         second: {"at": "2026-11-01T04:15:00"}}))
        codes = refresh.default_codes()
        n = len(jw.SERVICES) + len(jw.STORES)
        self.assertEqual(codes[:n], list(jw.SERVICES) + list(jw.STORES))
        self.assertEqual(sorted(codes[n:]), sorted(jw.CHANNELS))
        self.assertEqual(codes[-2:], [second, first])
        self.assertEqual(codes[n], list(jw.CHANNELS)[2])


class Recommend(TempData):
    def test_a_pick_only_on_a_channel_is_offered_and_carries_its_channels(self):
        titles = [rec("c1", "Copperline", chans=(STARZ,)), rec("gone", "Gone Nowhere")]
        styles = [{"id": "s", "name": "S", "read": "", "picks": [{"id": "c1", "note": "n"}, {"id": "gone", "note": "n"}]}]
        out, gone, _ = recommend.build_styles(styles, titles)
        self.assertEqual(out[0]["picks"][0]["channels"], on(STARZ))
        self.assertEqual(gone, ["S: gone"])
        self.assertEqual(recommend.card(rec("x", "X"))["channels"], {})
        self.assertEqual(recommend.card(dict(rec("x", "X"), channels=None))["channels"], {})

    def test_channel_only_titles_get_a_heap_shelf_of_their_own(self):
        ranked = [{"id": i, "services": {"amp": "u"}, "extra": {}, "channels": {}} for i in range(3)] + \
                 [{"id": f"c{i}", "services": {}, "extra": {}, "channels": on(STARZ)} for i in range(3)] + \
                 [{"id": "inc", "services": {"amp": "u"}, "extra": {}, "channels": on(STARZ)}]
        self.assertEqual(recommend.shelves(ranked[3]), ["+amp"])
        self.assertEqual(recommend.shelves(ranked[-1]), ["amp"])
        self.assertEqual([r["id"] for r in recommend.keep_per_service(ranked, 2)], [0, 1, "c0", "c1"])

    def test_recs_json_carries_channels_for_picks_and_the_heap(self):
        people = {"directors": ["Ines Quillholt"], "cast": ["Bram Ostery", "Sabine Vellane"]}
        watched = rec("w", "The Harbor Ledger", 2019, services={"amp": "u"}, typ="tv", genres=["crm", "drm"],
                      imdb=8.0, votes=50000, **people)
        pick = rec("p", "Saltgrass Parish", 2021, chans=(BRITBOX,), typ="tv", genres=["crm"], imdb=7.9, votes=20000, **people)
        heap = rec("h", "Low Tide at Korvane", 2022, chans=(STARZ, SHUDDER), typ="tv", genres=["crm", "drm"],
                   imdb=7.6, votes=12000, **people)
        filler = [rec(f"f{i}", f"Filler {i}", 2010, services={"nfx": "u"}, genres=["cmy"], imdb=6.0, votes=3000)
                  for i in range(5)]
        (self.dir / "catalog.json").write_text(json.dumps({"titles": [watched, pick, heap] + filler, "fetched": {}}))
        (self.dir / "history.json").write_text(json.dumps([{
            "key": "tv:the harbor ledger", "type": "tv", "name": "The Harbor Ledger", "last": "2026-11-01",
            "plays": 20, "episodes": 20, "meta": watched}]))
        (self.dir / "styles.json").write_text(json.dumps([{"id": "s", "name": "S", "read": "r",
                                                            "picks": [{"id": "p", "note": "n"}], "watched": []}]))
        with mock.patch.object(stats, "write"), contextlib.redirect_stdout(io.StringIO()) as out:
            recommend.main()
        self.assertNotIn("dropped", out.getvalue())
        recs = json.loads((self.dir / "recs.json").read_text())
        self.assertEqual(recs["styles"][0]["picks"][0]["channels"], on(BRITBOX))
        by = {h["id"]: h for h in recs["heap"]}
        self.assertEqual(by["h"]["channels"], on(STARZ, SHUDDER))
        self.assertEqual((by["h"]["services"], by["h"]["extra"]), ({}, {}))
        self.assertEqual(by["f0"]["channels"], {})
        self.assertIn("amp", recs["services"])


class Candidates(TempData):
    def test_channels_lists_what_only_a_channel_carries(self):
        titles = [rec("inc", "Included Too", services={"nfx": "u"}, chans=(STARZ,), votes=900),
                  rec("ch", "Channel Only", chans=(STARZ, SHUDDER), votes=500),
                  rec("ap", "Apple Channel Only", chans=(APPLE_STARZ,), votes=100),
                  rec("seen", "Seen Already", chans=(STARZ,)),
                  rec("rent", "Rent Only", extra={"amp": {"url": "u", "rent": 2.99}})]
        (self.dir / "catalog.json").write_text(json.dumps({"titles": titles, "fetched": {}}))
        (self.dir / "history.json").write_text(json.dumps([{"key": "movie:seen already", "type": "movie",
                                                             "name": "Seen Already", "last": "2026-01-01"}]))
        got = candidates.find(channels=True)
        self.assertEqual([t["id"] for t in got], ["ch", "ap"])
        self.assertEqual([t["id"] for t in candidates.find(channels=True, service=["atp"])], ["ap"])
        self.assertEqual([t["id"] for t in candidates.find(extra=True)], ["rent"])
        self.assertEqual(candidates.where(got[0], channels=True), "amp:Shudder/Starz")
        self.assertEqual(candidates.where(got[1], channels=True), "atp:Starz")


class CatalogRuns(TempData):
    def test_channels_are_summed_under_their_service(self):
        log = {"amp": {"at": "2026-12-14T04:15:00", "titles": 100, "added": 1, "retired": 2},
               "amz": {"at": "2026-12-14T05:00:00", "titles": 900, "added": 3, "retired": 0},
               STARZ: {"at": "2026-12-14T06:00:00", "titles": 30, "added": 4, "retired": 1},
               SHUDDER: {"at": "2026-12-14T06:10:00", "titles": 20, "added": 2, "retired": 0},
               "amp:channels": {"at": "2026-12-14T06:10:00", "titles": 45},
               APPLE_STARZ: {"at": "2026-12-14T07:00:00", "titles": 9, "added": None, "retired": None}}
        fetch_catalog.runs_path().write_text(json.dumps(log))
        runs = serve.catalog_runs()
        self.assertEqual([e["code"] for e in runs["amp"]], ["amp", "amz", "amp:channels"])
        self.assertEqual(runs["amp"][-1], {"code": "amp:channels", "channels": True, "store": False,
                                           "at": "2026-12-14T06:10:00", "titles": 45, "added": 6, "retired": 1,
                                           "count": 2})
        self.assertEqual(runs["atp"], [{"code": "atp:channels", "channels": True, "store": False,
                                        "at": "2026-12-14T07:00:00", "titles": 9, "added": None, "retired": None,
                                        "count": 1}])
        self.assertNotIn("nfx", runs)


if __name__ == "__main__":
    unittest.main()
