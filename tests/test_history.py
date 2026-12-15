"""Run with: python3 -m unittest discover tests"""
import pathlib
import sys
import json
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import history  # noqa: E402
import recommend  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import serve  # noqa: E402
import fetch_catalog  # noqa: E402
import jw  # noqa: E402


class SplitSeason(unittest.TestCase):
    def test_season_suffixes_fold_into_one_show(self):
        cases = {
            "Hollowmere Season 3": ("Hollowmere", 3),
            "Copper Twin, Season 2": ("Copper Twin", 2),
            "The Saga of Brine: The Drowned Crown - Season 3": ("The Saga of Brine: The Drowned Crown", 3),
            "Night Orchard: The Complete Fifth Season": ("Night Orchard", 5),
            "The Legend of Tamsin Book 2": ("The Legend of Tamsin", 2),
            "The Understudy Life - Season 1: Marguerite": ("The Understudy Life", 1),
            "Mend Your Fences : S11": ("Mend Your Fences", 11),
            "TOWER OF GLASS, THE - Season 3": ("The TOWER OF GLASS", 3),
            "Kumo Kara Yuusha! (English Dubbed)": ("Kumo Kara Yuusha!", None),
            "Letters from the Reef": ("Letters from the Reef", None),
        }
        for raw, want in cases.items():
            self.assertEqual(history.split_season(raw), want, raw)

    def test_norm_ignores_articles_case_and_punctuation(self):
        self.assertEqual(history.norm("The TOWER OF GLASS"), history.norm("Tower of Glass, The".replace(", The", "")))
        self.assertEqual(history.norm("Brisa, the Smuggler’s Daughter"), "brisa the smugglers daughter")


class Scoring(unittest.TestCase):
    def test_one_episode_counts_less_than_a_finished_show(self):
        one = {"type": "tv", "episodes": 1, "plays": 1}
        many = {"type": "tv", "episodes": 60, "plays": 60}
        self.assertLess(recommend.engagement(one), recommend.engagement(many))

    def test_foreign_and_blank_ratings_group_as_not_rated(self):
        self.assertEqual(recommend.rating_group("PG-13"), "PG-13")
        self.assertEqual(recommend.rating_group("TVY7"), "TV-Y7")
        for raw in ("", None, "A12", "18+", "UNRATED"):
            self.assertEqual(recommend.rating_group(raw), "NR")



class Seen(unittest.TestCase):
    def test_longer_export_name_still_marks_the_title_seen(self):
        hist = [{"type": "movie", "name": "Captain Vell and the Thieves of the Sunken Bell", "meta": None}]
        ids, names = recommend.seen_keys(hist, {})
        thieves = {"id": "x1", "type": "movie", "title": "Thieves of the Sunken Bell"}
        voyage = {"id": "x2", "type": "movie", "title": "Captain Vell and the Final Voyage"}
        self.assertTrue(recommend.is_seen(thieves, ids, names))
        self.assertFalse(recommend.is_seen(voyage, ids, names))


class SeenAcrossNames(unittest.TestCase):
    def seen(self, hist, typ, title, imdb_id=None):
        ids, names = recommend.seen_keys(hist, {})
        return recommend.is_seen({"id": "x", "type": typ, "title": title, "imdb_id": imdb_id}, ids, names)

    def test_a_subtitle_watched_under_a_series_prefix_counts(self):
        hist = [{"type": "movie", "name": "Starfall: The Iron Moon Rises"},
                {"type": "movie", "name": "Starfall: Return of the Exile"}]
        self.assertTrue(self.seen(hist, "movie", "The Iron Moon Rises"))
        self.assertTrue(self.seen(hist, "movie", "Starfall: Episode III - Return of the Exile"))
        self.assertFalse(self.seen(hist, "tv", "The Iron Moon Rises"))
        self.assertFalse(self.seen(hist, "movie", "Starfall: Episode II - Fall of the Beacon"))

    def test_the_same_work_under_another_title_is_caught_by_imdb_id(self):
        hist = [{"type": "tv", "name": "The Tidebreakers", "meta": {"id": "ts1", "type": "tv", "title": "The Tidebreakers", "imdb_id": "tt9000001"}}]
        self.assertTrue(self.seen(hist, "tv", "Shiokaze no Senshi", "tt9000001"))
        self.assertFalse(self.seen(hist, "tv", "Shiokaze no Senshi", "tt0000001"))
        self.assertFalse(self.seen(hist, "tv", "Shiokaze no Senshi"))


class Watched(unittest.TestCase):
    META = {k: None for k in recommend.CARD_FIELDS}

    def rec(self, key, last, meta_id=None):
        typ, name = key.split(":")
        meta = dict(self.META, id=meta_id, type=typ, title=name.title(), genres=["fnt"], rating="PG", services={}) if meta_id else None
        return {"key": key, "type": typ, "name": name.title(), "last": last, "meta": meta}

    def test_newest_first_tagged_with_style_and_deduplicated(self):
        hist = [
            self.rec("movie:thistlewick", "2019-05-01", "tm1"),
            self.rec("tv:hollowmere", "2024-02-03", "ts2"),
            self.rec("movie:amaya", "2021-01-01", "tm3"),
            self.rec("movie:umi no kuni no amaya", "2025-06-01", "tm3"),  # same film, second export name
            self.rec("movie:mystery tape", "2020-01-01"),          # unidentified, filed by hand
            self.rec("movie:workout video", "2026-01-01"),         # unidentified, unfiled
        ]
        styles = [{"id": "legends", "watched": ["movie:thistlewick", "movie:mystery tape"]},
                  {"id": "handdrawn", "watched": ["movie:amaya"]}]
        got = recommend.build_watched(hist, styles)
        self.assertEqual([c["id"] for c in got], ["tm3", "ts2", "h:movie:mystery tape", "tm1"])
        self.assertEqual([c["last"] for c in got], ["2025-06-01", "2024-02-03", "2020-01-01", "2019-05-01"])
        self.assertEqual([c["style"] for c in got], ["handdrawn", None, "legends", "legends"])
        self.assertEqual(got[0]["rg"], "PG")


class Marks(unittest.TestCase):
    def test_a_dated_mark_is_stored_with_its_day_and_read_back_as_its_verdict(self):
        fb = serve.apply_mark({}, "ts1", "seen", "2026-12-01")
        self.assertEqual(fb, {"ts1": {"verdict": "seen", "date": "2026-12-01"}})
        self.assertEqual(recommend.verdict_of(fb["ts1"]), "seen")
        ids, _ = recommend.seen_keys([], fb)
        self.assertIn("ts1", ids)

    def test_an_undated_mark_stays_a_bare_verdict_and_none_clears_it(self):
        fb = serve.apply_mark({}, "tm2", "nope")
        self.assertEqual(fb, {"tm2": "nope"})
        self.assertEqual(recommend.verdict_of(fb["tm2"]), "nope")
        self.assertEqual(serve.apply_mark(fb, "tm2", None), {})

    def test_bad_verdicts_and_dates_are_refused(self):
        for verdict, date in (("loved", None), ("seen", "2026-13-40"), ("seen", "last week"), ("seen", 20261201)):
            with self.assertRaises(ValueError):
                serve.apply_mark({}, "ts1", verdict, date)


def title(tid, typ, name, year, services, votes=5000):
    rec = {k: None for k in recommend.CARD_FIELDS}
    rec.update(id=tid, type=typ, title=name, year=year, genres=["drm"], services=services, votes=votes)
    return rec


class Services(unittest.TestCase):
    def test_slim_keeps_subscription_offers_for_known_services_only(self):
        node = {"id": "ts9", "objectType": "SHOW", "content": {"title": "Kessan", "originalReleaseYear": 2022}, "offers": [
            {"monetizationType": "FLATRATE", "standardWebURL": "https://d/kessan", "package": {"shortName": "dnp"}},
            {"monetizationType": "BUY", "standardWebURL": "https://p/buy", "package": {"shortName": "amp"}},
            {"monetizationType": "FLATRATE", "standardWebURL": "https://x/kessan", "package": {"shortName": "zzz"}},
            {"monetizationType": "FLATRATE", "standardWebURL": "https://n/kessan", "package": {"shortName": "nfx"}},
            {"monetizationType": "FLATRATE", "standardWebURL": "https://pp/essential", "package": {"shortName": "ppe"}},
            {"monetizationType": "FLATRATE", "standardWebURL": "https://pp/premium", "package": {"shortName": "ppp"}},
        ]}
        rec = jw.slim(node)
        # Paramount+ tiers fold into the one Paramount+ code; the first link wins.
        self.assertEqual(rec["services"], {"nfx": "https://n/kessan", "dnp": "https://d/kessan", "pmp": "https://pp/essential"})
        self.assertEqual(list(rec["services"]), ["nfx", "dnp", "pmp"])
        self.assertEqual((rec["type"], rec["title"], rec["year"]), ("tv", "Kessan", 2022))

    def test_merge_replaces_refetched_titles_and_strips_the_fetched_service_from_the_rest(self):
        old = [title("a", "tv", "Left Netflix", 2010, {"amp": "u", "nfx": "u"}),
               title("b", "tv", "Still On Both", 2011, {"amp": "u"}),
               title("c", "movie", "Prime Only", 2012, {"amp": "u"})]
        fresh = {"b": title("b", "tv", "Still On Both", 2011, {"amp": "u", "nfx": "u2"}),
                 "d": title("d", "tv", "New", 2024, {"nfx": "u"})}
        got = {t["id"]: t["services"] for t in fetch_catalog.merge(old, fresh, ["nfx"])}
        self.assertEqual(got, {"a": {"amp": "u"}, "b": {"amp": "u", "nfx": "u2"}, "c": {"amp": "u"}, "d": {"nfx": "u"}})
        self.assertEqual(old[0]["services"], {"amp": "u", "nfx": "u"})  # input left alone

    def test_slim_keeps_the_cheapest_rent_and_buy_price_of_each_store_under_its_service(self):
        def offer(kind, code, price=None, url="https://a/x"):
            return {"monetizationType": kind, "retailPriceValue": price, "standardWebURL": url, "package": {"shortName": code}}
        node = {"id": "tm1", "objectType": "MOVIE", "content": {"title": "Sandglass"}, "offers": [
            offer("RENT", "amz", 5.99), offer("RENT", "amz", 3.99), offer("BUY", "amz", 14.99), offer("BUY", "amz", 9.99),
            offer("BUY", "itu", 12.99, "https://tv/x"), offer("RENT", "vdu", 0.99), offer("BUY", "adb", 8.94),
            offer("FLATRATE", "mxx"), offer("FLATRATE", "amz")]}
        rec = jw.slim(node)
        self.assertEqual(rec["extra"], {"amp": {"url": "https://a/x", "rent": 3.99, "buy": 9.99},
                                        "atp": {"url": "https://tv/x", "buy": 12.99}})
        self.assertEqual(rec["services"], {"mxx": "https://a/x"})  # a store is never "included"

    def test_merge_retires_from_a_store_and_drops_a_title_left_nowhere(self):
        deal = {"url": "u", "rent": 3.99}
        old = [dict(title("a", "movie", "Left The Store", 1999, {}), extra={"amp": deal}),
               dict(title("b", "movie", "Left The Store, Still Included", 1999, {"nfx": "u"}), extra={"amp": deal}),
               dict(title("c", "movie", "Apple Store Only", 1999, {}), extra={"atp": deal}),
               title("d", "movie", "Included On Prime", 1999, {"amp": "u"})]
        fresh = {"e": dict(title("e", "movie", "New In Store", 2026, {}), extra={"amp": deal})}
        got = {t["id"]: (t["services"], t["extra"]) for t in fetch_catalog.merge(old, fresh, ["amz"])}
        self.assertEqual(got, {"b": ({"nfx": "u"}, {}), "c": ({}, {"atp": deal}), "d": ({"amp": "u"}, {}),
                               "e": ({}, {"amp": deal})})
        self.assertTrue(fetch_catalog.in_library(fresh["e"], "amz"))
        self.assertFalse(fetch_catalog.in_library(old[3], "amz"))   # included on Prime is not the Prime store
        self.assertTrue(fetch_catalog.in_library(old[3], "amp"))

    def test_a_library_that_comes_back_far_smaller_is_not_believed(self):
        import tempfile, pathlib as pl
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            out = pl.Path(tmp) / "catalog.json"
            out.write_text(json.dumps({"fetched": {}, "titles": [title(f"t{i}", "tv", f"T{i}", 2020, {"nfx": "u"}) for i in range(10)]}))
            few = {"t0": title("t0", "tv", "T0", 2020, {"nfx": "u"})}
            with mock.patch.object(fetch_catalog, "OUT", out), mock.patch.object(fetch_catalog, "fetch_service", return_value=few):
                with self.assertRaises(fetch_catalog.FetchError):
                    fetch_catalog.main(["nfx"])
            self.assertEqual(len(json.loads(out.read_text())["titles"]), 10)  # nothing retired

    def test_a_pick_only_for_rent_still_counts_and_pay_extra_has_its_own_heap_shelf(self):
        rent = dict(title("r1", "movie", "Rent Me", 2001, {}), extra={"amp": {"url": "u", "rent": 3.99}})
        styles = [{"id": "s", "name": "S", "read": "", "picks": [{"id": "r1", "note": ""}]}]
        out, gone, _ = recommend.build_styles(styles, [rent])
        self.assertEqual((out[0]["picks"][0]["extra"], gone), ({"amp": {"url": "u", "rent": 3.99}}, []))
        ranked = [{"id": i, "services": {"amp": "u"}, "extra": {}} for i in range(3)] + \
                 [{"id": f"x{i}", "services": {}, "extra": {"amp": {"url": "u"}}} for i in range(3)]
        self.assertEqual([r["id"] for r in recommend.keep_per_service(ranked, 2)], [0, 1, "x0", "x1"])

    def test_picks_resolve_by_id_or_by_title_and_report_what_is_missing(self):
        titles = [title("t1", "tv", "The Ninth Hearth", 2015, {"nfx": "u"}),
                  title("t2", "tv", "Wardstone", 2019, {"mxx": "u"}, votes=90000),
                  title("t3", "tv", "Wardstone", 2019, {"amp": "u"}, votes=10),      # same name, obscure
                  title("t4", "movie", "Wardstone", 2011, {"amp": "u"}),             # a film, not the show
                  title("t5", "tv", "Left Everything", 2001, {})]
        styles = [{"id": "s", "name": "S", "read": "", "picks": [
            {"find": ["tv", "the ninth hearth", 2015], "note": "n1"},
            {"find": ["tv", "Wardstone", 2019], "note": "n2"},
            {"find": ["tv", "Not Fetched Yet", 2020], "title": "Not Fetched Yet", "note": ""},
            {"id": "t5", "title": "Left Everything", "note": ""},
            {"id": "t1", "note": "duplicate of the first"},
        ]}]
        out, gone, waiting = recommend.build_styles(styles, titles)
        self.assertEqual([(p["id"], p["note"]) for p in out[0]["picks"]], [("t1", "n1"), ("t2", "n2")])
        self.assertEqual(gone, ["S: Left Everything"])
        self.assertEqual(waiting, ["S: Not Fetched Yet"])

    def test_heap_keeps_the_top_of_every_service(self):
        ranked = [{"id": i, "services": {"amp": "u"}} for i in range(5)] + [{"id": "n1", "services": {"nfx": "u"}},
                  {"id": "both", "services": {"amp": "u", "nfx": "u"}}, {"id": "n2", "services": {"nfx": "u"}},
                  {"id": "n3", "services": {"nfx": "u"}}]
        got = [r["id"] for r in recommend.keep_per_service(ranked, 3)]
        self.assertEqual(got, [0, 1, 2, "n1", "both", "n2"])


if __name__ == "__main__":
    unittest.main()
