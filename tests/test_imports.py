"""Run with: python3 -m unittest discover tests"""
import datetime
import io
import json
import pathlib
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import enrich_history  # noqa: E402
import fetch_catalog  # noqa: E402
import history  # noqa: E402
import imports  # noqa: E402
import jw  # noqa: E402
import recommend  # noqa: E402


def zipped(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


class InTempDir(unittest.TestCase):
    """Points every data path at a temp dir; no catalog unless a test writes one."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.patches = [
            mock.patch.object(history, "EXPORT", self.tmp / "watch-history-export.csv"),
            mock.patch.object(history, "HISTORY_DIR", self.tmp / "history"),
            mock.patch.object(enrich_history, "CATALOG", self.tmp / "catalog.json"),
            mock.patch.object(enrich_history, "CACHE", self.tmp / "history_lookup.json"),
            mock.patch.object(enrich_history, "OUT", self.tmp / "history.json"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def catalog(self, titles):
        (self.tmp / "catalog.json").write_text(json.dumps({"titles": titles}))


class Providers(unittest.TestCase):
    def test_one_guide_per_service_in_order_with_what_the_page_shows(self):
        self.assertEqual(list(imports.PROVIDERS), list(jw.SERVICES))
        for code, p in imports.PROVIDERS.items():
            self.assertEqual(p["name"], jw.SERVICES[code])
            self.assertTrue(p["summary"] and p["file"] and p["link"].startswith("https://"))
            self.assertTrue(p["methods"] and p["trouble"])
            for m in p["methods"]:
                self.assertTrue(m["name"] and m["time"] and m["checked"] and m["get"])
                self.assertIsInstance(m["ok"], bool)
                self.assertGreaterEqual(len(m["steps"]), 3)
                for st in m["steps"]:
                    self.assertTrue(st["do"])
                    self.assertLessEqual(set(st), {"do", "more", "link", "script"})
                    self.assertTrue("link" not in st or st["link"]["url"].startswith("https://") and st["link"]["label"])
            self.assertTrue(all(len(t) == 2 and all(t) for t in p["trouble"]))

    def test_a_script_a_guide_shows_is_a_file_the_app_serves(self):
        scripts = [st["script"] for p in imports.PROVIDERS.values() for m in p["methods"] for st in m["steps"] if "script" in st]
        self.assertEqual(scripts, ["export/prime-watch-history.js"])
        for path in scripts:
            self.assertTrue((pathlib.Path(__file__).resolve().parent.parent / "web" / path).is_file())

    def test_the_typed_list_the_guides_describe_is_read(self):
        rows = imports.parse("mxx", b"2026-03-14, Quillon\nCold Harbor\n", "list.txt")
        self.assertEqual(sorted(r[2] for r in rows), ["Cold Harbor", "Quillon"])
        self.assertIn("2026-03-14", {r[0] for r in rows})


class Prime(InTempDir):
    def test_headerless_export(self):
        data = ('"2026-10-14","Series","Letters from the Reef","Episode 2: Low Water"\r\n'
                '"2026-10-13","Movie","The Salt Clerk",""\r\n\r\n').encode()
        self.assertEqual(imports.parse("amp", data), [
            ("2026-10-14", "Series", "Letters from the Reef", "Episode 2: Low Water"),
            ("2026-10-13", "Movie", "The Salt Clerk", "")])

    def test_scraper_exports_with_a_header(self):
        v2 = b"Date Watched,Type,Title,Episode\n2026-10-14,Series,Hollowmere Season 3,Episode 1: The Lantern Keeper\n" \
             b"2026-10-13,Movie,The Salt Clerk,\n"
        v3 = ("﻿Date Watched,Type,Title,Episode Title,Global Title Identifier,Episode Global Title Identifier,"
              "Path,Episode Path,Image URL\n"
              "2026-10-14 21:04:05.123,Series,Hollowmere Season 3,The Lantern Keeper,amzn1.x,amzn1.y,/p,/e,https://i\n"
              "2026-10-13 20:00:00.000,Movie,The Salt Clerk,,amzn1.z,,/m,,https://i\n").encode()
        want = [("2026-10-14", "Series", "Hollowmere Season 3", "Episode 1: The Lantern Keeper"),
                ("2026-10-13", "Movie", "The Salt Clerk", "")]
        self.assertEqual(imports.parse("amp", v2), want)
        self.assertEqual(imports.parse("amp", v3), [("2026-10-14", "Series", "Hollowmere Season 3", "The Lantern Keeper"),
                                                    ("2026-10-13", "Movie", "The Salt Clerk", "")])

    def test_amazon_data_request_drops_promos_and_splits_episode_titles(self):
        csv_text = (
            "﻿Playback Start Datetime (UTC),Playback End Datetime (UTC),Title,Seconds Viewed,"
            "Material Type Description,City\n"
            '2026-03-24 00:47:45,2026-03-24 02:08:07,"""My Night Shift-Ward Nine - Season 4""",1246.2,"""Feature""","""Not available"""\n'
            '2026-03-25 00:47:45,2026-03-25 02:08:07,"""My Second Opinion-Ward Nine - Season 4""",1246.2,"""Full""",x\n'
            '2026-03-26 00:47:45,Not available,"""Pilot-Moth-Girl - Season 1""",1246.2,"""Feature""",x\n'
            '2026-03-27 00:47:45,Not available,"""Moth-Girl""",12,"""Trailer""",x\n'
            '2026-03-28 00:47:45,Not available,"""The Salt Clerk""",9000,"""Feature""",x\n'
            '2026-03-29 00:47:45,Not available,"""Coming Soon""",30,"""Promo""",x\n')
        data = zipped({"PrimeVideo.ViewingHistory/PrimeVideo.ViewingHistory.csv": csv_text,
                       "Retail.OrderHistory/Retail.OrderHistory.csv": "Order Date,Product Name\n2026-01-01,Kettle\n"})
        self.assertEqual(imports.parse("amp", data), [
            ("2026-03-24", "Series", "Ward Nine Season 4", "My Night Shift"),
            ("2026-03-25", "Series", "Ward Nine Season 4", "My Second Opinion"),
            ("2026-03-26", "Series", "Moth-Girl Season 1", "Pilot"),
            ("2026-03-28", "Movie", "The Salt Clerk", "")])

    def test_pre_2020_data_request(self):
        data = b"Playback Hour,Video Type,Title\n12/14/2019 20:00:00,Movie,The Salt Clerk\n" \
               b"12/15/2019 21:00:00,Episode,Pilot-Hollowmere - Season 1\n"
        self.assertEqual(imports.parse("amp", data), [("2019-12-14", "Movie", "The Salt Clerk", ""),
                                                      ("2019-12-15", "Series", "Hollowmere Season 1", "Pilot")])


class Netflix(InTempDir):
    SIMPLE = ("Title,Date\n"
              '"Hollow Pines: Season 1: Chapter One: The Lights in the Quarry","12/14/26"\n'
              '"Tidewater: Limited Series: First Light","12/13/26"\n'
              '"The Salt Clerk","12/12/26"\n'
              '"Operation: Lantern - Undertow","12/11/2026"\n'
              '"Fern and Mabel: The Move","12/10/26"\n'
              '"Fern and Mabel: The Wake","12/09/26"\n'
              '"Fern and Mabel: The Toast","12/08/26"\n'
              '"The Vault Crew: Part 2: Episode 3","12/07/26"\n'
              '"The Glass Orchard and the Salt King: Part 1","12/06/26"\n')

    def test_viewing_history_series_and_movies(self):
        self.assertEqual(imports.parse("nfx", self.SIMPLE.encode(), "NetflixViewingHistory.csv"), [
            ("2026-12-14", "Series", "Hollow Pines Season 1", "Chapter One: The Lights in the Quarry"),
            ("2026-12-13", "Series", "Tidewater", "First Light"),
            ("2026-12-12", "Movie", "The Salt Clerk", ""),
            ("2026-12-11", "Movie", "Operation: Lantern - Undertow", ""),
            ("2026-12-10", "Series", "Fern and Mabel", "The Move"),
            ("2026-12-09", "Series", "Fern and Mabel", "The Wake"),
            ("2026-12-08", "Series", "Fern and Mabel", "The Toast"),
            ("2026-12-07", "Series", "The Vault Crew Season 2", "Episode 3"),
            ("2026-12-06", "Movie", "The Glass Orchard and the Salt King: Part 1", "")])
        self.assertEqual(history.split_season("Hollow Pines Season 1"), ("Hollow Pines", 1))

    def test_a_prefix_seen_twice_is_a_movie_unless_the_catalog_says_show(self):
        data = b"Title,Date\nMurk: Secrets,1/2/26\nMurk: Lies,1/1/26\n"
        self.assertEqual([r[1] for r in imports.parse("nfx", data)], ["Movie", "Movie"])
        self.catalog([{"type": "tv", "title": "Murk"}])
        self.assertEqual(imports.parse("nfx", data), [("2026-01-02", "Series", "Murk", "Secrets"),
                                                      ("2026-01-01", "Series", "Murk", "Lies")])

    def test_the_catalog_keeps_a_film_franchise_a_film(self):
        data = b"Title,Date\nComet Rider: A New Orbit,1/3/26\nComet Rider: Return of the Moons,1/2/26\n" \
               b"Comet Rider: The Iron Tide,1/1/26\n"
        self.assertEqual({r[1] for r in imports.parse("nfx", data)}, {"Series"})  # no catalog: a guess
        self.catalog([{"type": "movie", "title": t} for t in
                      ("Comet Rider: A New Orbit", "Comet Rider: Return of the Moons", "Comet Rider: The Iron Tide")])
        self.assertEqual({r[1] for r in imports.parse("nfx", data)}, {"Movie"})

    def test_date_forms(self):
        for raw, want in (("14/12/2026", "2026-12-14"), ("2026-12-14", "2026-12-14"), ("12/14/26", "2026-12-14")):
            got = imports.parse("nfx", f"Title,Date\nThe Salt Clerk,{raw}\n".encode())
            self.assertEqual(got[0][0], want, raw)
        # one day-first date in the column makes the whole column day-first
        got = imports.parse("nfx", b"Title,Date\nA Film,13/01/26\nAnother Film,02/01/26\n")
        self.assertEqual([r[0] for r in got], ["2026-01-13", "2026-01-02"])

    def test_data_request_zip_skips_trailers(self):
        activity = ("Profile Name,Start Time,Duration,Attributes,Title,Supplemental Video Type,Device Type,"
                    "Bookmark,Latest Bookmark,Country\n"
                    "Kid,2026-12-01 20:15:00,00:48:12,,Hollow Pines: Season 1: Chapter One: The Lights in "
                    "the Quarry,,Smart TV,00:48:12,00:48:12,US (United States)\n"
                    "Kid,2026-12-01 20:10:00,00:01:00,,Hollow Pines: Season 2 (Trailer),TRAILER,Smart TV,"
                    "00:01:00,00:01:00,US (United States)\n"
                    "Kid,2026-12-02 21:30:00,01:52:30,,The Salt Clerk,,iPhone,01:52:30,01:52:30,US (United States)\n")
        data = zipped({"CONTENT_INTERACTION/ViewingActivity.csv": activity,
                       "CONTENT_INTERACTION/MyList.csv": "Profile Name,Title Name,Country,Utc Title Add Date\n"
                                                         "Kid,Murk,US,2026-01-01\n"})
        self.assertEqual(sorted(imports.parse("nfx", data)), [
            ("2026-12-01", "Series", "Hollow Pines Season 1", "Chapter One: The Lights in the Quarry"),
            ("2026-12-02", "Movie", "The Salt Clerk", "")])


class Generic(InTempDir):
    def test_odd_headers_separate_series_and_episode_columns(self):
        data = ("Profile;Show Name;Episode Title;Season Number;Episode Number;Watched At (UTC);Release Date\n"
                "a;Ember Road;Long, Long Way;1;3;2026-02-01T20:00:00Z;2023-01-29\n"
                "a;;Sandglass: Part Two;;;2026-02-02T20:00:00Z;2024-03-01\n").encode("utf-16")
        self.assertEqual(imports.parse("mxx", data), [
            ("2026-02-01", "Series", "Ember Road Season 1", "Long, Long Way"),
            ("2026-02-02", "Movie", "Sandglass: Part Two", "")])

    def test_tsv_with_a_content_type_column_and_a_preamble(self):
        data = (b"Report generated 2026-12-01\n\nContent Title\tContent Type\tDate Played\n"
                b"Quillon\tEpisode\t11/02/2026\nWren and Daughter\tMovie\t11/03/2026\nSomething\tTrailer\t11/04/2026\n")
        self.assertEqual(imports.parse("atp", data), [("2026-11-02", "Series", "Quillon", ""),
                                                      ("2026-11-03", "Movie", "Wren and Daughter", "")])

    def test_json_with_epoch_times(self):
        doc = {"user": {"region": "US"}, "history": [
            {"program": {"title": "Coldwater Ranch", "type": "series"}, "episodeTitle": "Firstlight", "watchedAt": 1764633600},
            {"program": {"title": "Skyline: Outrider", "type": "movie"}, "watchedAt": 1764720000000},
        ]}
        self.assertEqual(imports.parse("pmp", json.dumps(doc).encode()), [
            ("2025-12-02", "Series", "Coldwater Ranch", "Firstlight"),
            ("2025-12-03", "Movie", "Skyline: Outrider", "")])

    def test_zip_picks_the_member_with_most_plays_and_prefers_known_names(self):
        small = "Title,Date\nThe Salt Clerk,2026-01-01\n"
        big = "Title,Date\n" + "".join(f"Film {i},2026-01-{i:02d}\n" for i in range(1, 6))
        self.assertEqual(len(imports.parse("pct", zipped({"a.csv": small, "b/c.csv": big, "readme.txt": "Hello"}))), 5)
        got = imports.parse("atp", zipped({"Apple Media Services/Video Play Activity.csv": small, "other.csv": big}))
        self.assertEqual(got, [("2026-01-01", "Movie", "The Salt Clerk", "")])

    def test_html_table(self):
        page = (b"<html><body><table><tr><th>Title</th><th>Date watched</th></tr>"
                b"<tr><td>The  Salt Clerk</td><td>Dec 14, 2026</td></tr></table></body></html>")
        self.assertEqual(imports.parse("mxx", page), [("2026-12-14", "Movie", "The Salt Clerk", "")])

    def test_plain_list_of_titles(self):
        today = datetime.date.today().isoformat()
        got = imports.parse("pct", b"The Salt Clerk\r\n\r\n2026-11-02\tThe Branch: Season 2: The Awards Night\n")
        self.assertEqual(got, [(today, "Movie", "The Salt Clerk", ""),
                               ("2026-11-02", "Series", "The Branch Season 2", "The Awards Night")])
        self.assertEqual(imports.parse("pct", b"2026-11-02,Salt, Smoke & Mirrors\n"),
                         [("2026-11-02", "Movie", "Salt, Smoke & Mirrors", "")])

    def test_unreadable_files_raise_a_message(self):
        with self.assertRaisesRegex(ValueError, r"saw: Order Id, Amount, Currency"):
            imports.parse("nfx", b"Order Id,Amount,Currency\n1,2,USD\n3,4,USD\n")
        with self.assertRaisesRegex(ValueError, "JSON"):
            imports.parse("pmp", b'[{"a": 1}, {"a": 2}]')
        with self.assertRaisesRegex(ValueError, "ZIP"):
            imports.parse("atp", zipped({"notes.txt": "hello"}))
        with self.assertRaisesRegex(ValueError, "empty"):
            imports.parse("atp", b"  \n")
        with self.assertRaisesRegex(ValueError, "not a watch history"):   # binary is not a list of titles
            imports.parse("hlu", bytes(range(256)) * 4)
        with self.assertRaisesRegex(ValueError, "not a watch history"):
            imports.parse("hlu", ("x" * 500 + "\n").encode())


HULU_LAYOUT = """Personal Information Report
Watch History
Episode Name                 Series Name            Season   Last Played At


The First Shift at           Cold Harbor            3        14 Apr 2026 07:16:38
Brinewater


Marrowfield                  N/A                    N/A      19 May 2026 06:14:01


Evening News 11PM            Channel 9 News Desk    0        21 Oct 2025 06:15:00
\f
Episode Name                   Series Name                     Season   Last Played At

The First Snow                 Kestrel Court                   1


Devices And Logins
 Activation    Device Name    Device ID
 02 Feb 2026   Web Browser    0A1B2C3D4E5
"""

DISNEY_LAYOUT = """PROFILE SHEET
TITLES WATCHED
     Date            Service   Profile   Program                 Season
     18 Mar, 2026    disney    Kid       The Wager               Kessan Season 2
                                         The Lanternfolk Out
     04 Mar, 2026    disney    Kid       West
                                                                 Comet Rider: Tales of the
     22 Aug, 2025    disney    Kid       Episode 2               Undertow
"""


class Reports(InTempDir):
    def test_hulu_report(self):
        with mock.patch.object(imports, "pdf_text", return_value=HULU_LAYOUT) as pdf:
            got = imports.parse("hlu", b"%PDF-1.7 ...", "rtk-report-123.pdf")
        pdf.assert_called_once()
        self.assertEqual(got, [
            ("2026-04-14", "Series", "Cold Harbor Season 3", "The First Shift at Brinewater"),
            ("2026-05-19", "Movie", "Marrowfield", ""),
            ("2025-10-21", "Series", "Channel 9 News Desk", "Evening News 11PM"),
            ("2025-10-21", "Series", "Kestrel Court Season 1", "The First Snow")])  # undated: as old as the oldest

    def test_disney_report(self):
        with mock.patch.object(imports, "pdf_text", return_value=DISNEY_LAYOUT):
            got = imports.parse("dnp", b"%PDF-1.7 ...")
        self.assertEqual(got, [
            ("2026-03-18", "Series", "Kessan Season 2", "The Wager"),
            ("2026-03-04", "Movie", "The Lanternfolk Out West", ""),
            ("2025-08-22", "Series", "Comet Rider: Tales of the Undertow", "Episode 2")])

    def test_a_pdf_without_either_table_or_without_poppler(self):
        with mock.patch.object(imports, "pdf_text", return_value="Some other letter\n"):
            with self.assertRaisesRegex(ValueError, "No watch-history table"):
                imports.parse("hlu", b"%PDF-1.7 ...")
        with mock.patch.object(imports.shutil, "which", return_value=None), \
                mock.patch.object(imports.os.path, "exists", return_value=False):
            with self.assertRaisesRegex(ValueError, "poppler"):
                imports.parse("dnp", b"%PDF-1.7 ...")


class Storage(InTempDir):
    def test_add_twice_keeps_new_plays_only_and_the_raw_upload(self):
        first = b"Title,Date\nThe Salt Clerk,12/01/26\nMurk: Season 1: Secrets,12/02/26\n"
        second = b"Title,Date\nMurk: Season 1: Secrets,12/02/26\nMurk: Season 1: Lies,12/03/26\n"
        a = imports.add("nfx", first, "NetflixViewingHistory.csv")
        self.assertEqual(a, {"rows": 2, "new_rows": 2, "titles": 2, "first": "2026-12-01", "last": "2026-12-02"})
        b = imports.add("nfx", second, "../NetflixViewingHistory (1).csv")
        self.assertEqual((b["rows"], b["new_rows"], b["titles"]), (2, 1, 1))
        rows = history.read_rows(self.tmp / "history" / "nfx.csv")
        self.assertEqual(len(rows), 3)
        lines = (self.tmp / "history" / "nfx.csv").read_text().splitlines()
        self.assertTrue(lines[0].startswith('"2026-12-03"'))  # newest first
        raws = sorted((self.tmp / "history" / "raw").iterdir())
        self.assertEqual(len(raws), 2)
        self.assertEqual({p.read_bytes() for p in raws}, {first, second})
        self.assertTrue(all(p.name.startswith("nfx-") and "/" not in p.name for p in raws))
        st = imports.status()
        self.assertEqual(list(st), ["nfx"])
        today = datetime.date.today().isoformat()
        nfx = st["nfx"]
        self.assertEqual({k: nfx[k] for k in ("rows", "titles", "first", "last", "uploaded")},
                         {"rows": 3, "titles": 2, "first": "2026-12-01", "last": "2026-12-03", "uploaded": today})
        # every upload is logged, and the plays say what was watched most, last, and when
        self.assertEqual([(u["date"], u["rows"], u["new_rows"]) for u in nfx["updates"]], [(today, 2, 1), (today, 2, 2)])  # newest first
        self.assertEqual(nfx["top"], [{"title": "Murk", "type": "tv", "plays": 2}, {"title": "The Salt Clerk", "type": "movie", "plays": 1}])
        self.assertEqual(nfx["latest"], {"title": "Murk", "type": "tv", "date": "2026-12-03"})
        self.assertEqual(nfx["years"], {"2026": 3})

    def test_a_bad_file_keeps_nothing(self):
        with self.assertRaises(ValueError):
            imports.add("nfx", b"Order Id,Amount\n1,2\n3,4\n", "x.csv")
        self.assertFalse((self.tmp / "history").exists())

    def test_prime_upload_is_checked_against_the_legacy_export(self):
        history.EXPORT.write_text('"2026-10-14","Movie","The Salt Clerk",""\n')
        got = imports.add("amp", b'"2026-10-14","Movie","The Salt Clerk",""\n"2026-12-01","Movie","Brassfield",""\n')
        self.assertEqual((got["rows"], got["new_rows"]), (2, 1))
        self.assertEqual(imports.status()["amp"]["rows"], 2)

    def test_load_merges_the_legacy_export_and_services_with_sources(self):
        history.EXPORT.write_text('"2026-10-14","Series","Hollowmere Season 3","Episode 1"\n'
                                  '"2026-10-13","Movie","The Salt Clerk",""\n')
        imports.add("amp", b'"2026-10-14","Series","Hollowmere Season 3","Episode 1"\n')
        imports.add("nfx", b"Title,Date\nThe Salt Clerk,12/01/26\nHollowmere: Season 4: Ash and Iron,12/02/26\n")
        imports.add("hlu", b"2026-12-03\tThe Salt Clerk\n")
        h = history.load()
        self.assertEqual(set(h), {"tv:hollowmere", "movie:salt clerk"})
        self.assertEqual(h["tv:hollowmere"]["sources"], ["amp", "nfx"])
        self.assertEqual((h["tv:hollowmere"]["plays"], h["tv:hollowmere"]["episodes"], h["tv:hollowmere"]["seasons"]), (2, 2, [3, 4]))
        self.assertEqual(h["movie:salt clerk"]["sources"], ["amp", "hlu", "nfx"])
        self.assertEqual((h["movie:salt clerk"]["first"], h["movie:salt clerk"]["last"], h["movie:salt clerk"]["plays"]),
                         ("2026-10-13", "2026-12-03", 3))


def node(tid, typ, title, votes=100):
    return {"node": {"id": tid, "objectType": "MOVIE" if typ == "movie" else "SHOW",
                     "content": {"title": title, "scoring": {"imdbVotes": votes}}, "offers": []}}


def card(tid, typ, title, votes):
    return {"id": tid, "type": typ, "title": title, "votes": votes, "services": {}}


class Stats(unittest.TestCase):
    def test_every_play_keeps_its_day_and_service_and_clips_are_left_out(self):
        import stats
        rows = {"amp": {("2026-01-02", "Series", "Hollowmere Season 1", "Episode 1"), ("2026-01-03", "Series", "Hollowmere Season 2", "Episode 1"),
                        ("2026-02-01", "Movie", "Thistlewick", ""), ("2026-02-02", "Movie", "Episode 0: Trailer", ""),
                        ("2026-02-03", "Movie", "Unknown title name", "")},
                "nfx": {("2025-12-31", "Series", "Hollowmere Season 1", "Episode 2"), ("2026-03-01", "Movie", "Not In History Json", "")}}
        records = [{"key": "movie:thistlewick", "type": "movie", "name": "Thistlewick",
                    "meta": {"title": "Thistlewick", "genres": ["fnt", "eur"], "year": 1987, "runtime": 118, "poster": "p",
                             "released": "1987-06-12", "rating": "PG", "imdb": 6.8,
                             "cast": ["A", "B", "C", "D", "E", "F", "G"]}},
                   {"key": "tv:hollowmere", "type": "tv", "name": "Hollowmere", "meta": None},
                   {"key": "movie:unknown title name", "type": "movie", "name": "Unknown title name", "meta": None}]
        built = stats.build(records, rows)
        self.assertNotIn("today", built)  # only a household built for one fixed day carries its own "today"
        got = built["titles"]
        self.assertEqual([t["key"] for t in got], ["tv:hollowmere", "movie:thistlewick"])  # most played first
        self.assertEqual(got[0]["plays"], {"amp": [["2026-01-02", "S1 E1"], ["2026-01-03", "S2 E1"]],
                                           "nfx": [["2025-12-31", "S1 E2"]]})
        self.assertEqual((got[0]["title"], got[0]["genres"], got[0]["runtime"]), ("Hollowmere", [], None))
        self.assertEqual((got[0]["released"], got[0]["rating"], got[0]["imdb"], got[0]["cast"]), (None, None, None, []))
        self.assertEqual((got[1]["genres"], got[1]["year"], got[1]["plays"]), (["fnt"], 1987, {"amp": [["2026-02-01", ""]]}))
        self.assertEqual((got[1]["released"], got[1]["rating"], got[1]["imdb"]), ("1987-06-12", "PG", 6.8))
        self.assertEqual(got[1]["cast"], ["A", "B", "C", "D", "E", "F"])  # first six only

    def test_plays_by_title_pairs_each_day_with_its_episode(self):
        import stats
        rows = {"amp": [("2026-01-02", "Series", "Hollowmere Season 1", "Episode 1"), ("2026-01-01", "Movie", "Thistlewick", "")]}
        got = stats.plays_by_title(rows)
        self.assertEqual({k: dict(v) for k, v in got.items()},
                         {"tv:hollowmere": {"amp": [["2026-01-02", "S1 E1"]]}, "movie:thistlewick": {"amp": [["2026-01-01", ""]]}})

    def test_episode_label(self):
        import stats
        self.assertEqual(stats.episode_label(2, "Episode 9: The Guide"), "S2 E9 The Guide")
        self.assertEqual(stats.episode_label(1, "Episode 1: Episode 1"), "S1 E1")
        self.assertEqual(stats.episode_label(None, "Episode 4: Corniche Ep. 4"), "E4")
        self.assertEqual(stats.episode_label(3, "The Late Watch"), "S3 The Late Watch")
        self.assertEqual(stats.episode_label(None, "The Late Watch"), "The Late Watch")
        self.assertEqual(stats.episode_label(1, "Episode 12"), "S1 E12")


class Enrichment(InTempDir):
    def setUp(self):
        super().setUp()
        self.patches.append(mock.patch.object(fetch_catalog, "PAUSE", 0))
        self.patches[-1].start()

    def write_history(self, names):
        rows = [f'"2026-12-{i + 1:02d}","Movie","{n}",""' for i, n in enumerate(names)]
        history.EXPORT.write_text("\n".join(rows) + "\n")

    def test_local_catalog_first_most_votes_wins_and_only_the_rest_are_searched(self):
        self.write_history(["The Salt Clerk", "Obscure Film"])
        self.catalog([card("tm1", "movie", "The Salt Clerk", 10), card("tm2", "movie", "The Salt Clerk", 900),
                      card("ts3", "tv", "Obscure Film", 50)])
        page = {"edges": [node("tm9", "movie", "Obscure Film")]}
        with mock.patch.object(jw, "popular", return_value=page) as pop:
            res = enrich_history.run(log=lambda *a: None)
        self.assertEqual(pop.call_count, 1)
        self.assertEqual(pop.call_args[0][0]["searchQuery"], "Obscure Film")
        self.assertEqual(res, {"watched": 2, "matched": 2, "looked_up": 1, "unmatched": []})
        out = {r["key"]: r["meta"]["id"] for r in json.loads(enrich_history.OUT.read_text())}
        self.assertEqual(out, {"movie:salt clerk": "tm2", "movie:obscure film": "tm9"})
        self.assertEqual(json.loads(enrich_history.CACHE.read_text())["movie:obscure film"]["id"], "tm9")

    def test_paced_capped_and_cached_misses_are_not_searched_again(self):
        self.write_history([f"Film {i}" for i in range(5)])
        enrich_history.CACHE.write_text(json.dumps({"movie:film 0": None}))
        with mock.patch.object(jw, "popular", return_value={"edges": []}) as pop, \
                mock.patch.object(enrich_history, "MAX_LOOKUPS", 3), \
                mock.patch.object(fetch_catalog, "PAUSE", 0.25), \
                mock.patch.object(enrich_history.time, "sleep") as sleep:
            res = enrich_history.run(log=lambda *a: None)
        self.assertEqual([c[0][0]["searchQuery"] for c in pop.call_args_list], ["Film 4", "Film 3", "Film 2"])
        self.assertEqual([c[0][0] for c in sleep.call_args_list], [0.25, 0.25])
        self.assertEqual(res["looked_up"], 3)
        self.assertEqual(res["unmatched"], ["Film 4", "Film 3", "Film 2", "Film 1", "Film 0"])
        self.assertEqual(set(json.loads(enrich_history.CACHE.read_text())),
                         {"movie:film 0", "movie:film 4", "movie:film 3", "movie:film 2"})

    def test_a_refusal_stops_the_lookups_and_is_not_cached(self):
        self.write_history(["Film A", "Film B", "Film C"])
        refused = urllib.error.HTTPError("https://x", 403, "Forbidden", {}, None)
        answers = [{"edges": [node("tm1", "movie", "Film C")]}, refused, {"edges": []}]
        with mock.patch.object(jw, "popular", side_effect=answers) as pop:
            res = enrich_history.run(log=lambda *a: None)
        self.assertEqual(pop.call_count, 2)
        self.assertEqual((res["matched"], res["unmatched"]), (1, ["Film B", "Film A"]))
        self.assertEqual(json.loads(enrich_history.CACHE.read_text()), {"movie:film c": mock.ANY})
        self.assertEqual(len(json.loads(enrich_history.OUT.read_text())), 3)


class Rebuild(InTempDir):
    def test_rebuild_identifies_then_rebuilds_the_picks(self):
        imports.add("nfx", b"Title,Date\nThe Salt Clerk,12/01/26\nUnknown Home Video,12/02/26\n")
        self.catalog([card("tm1", "movie", "The Salt Clerk", 10)])
        said = []
        with mock.patch.object(jw, "popular", return_value={"edges": []}), \
                mock.patch.object(fetch_catalog, "PAUSE", 0), \
                mock.patch.object(recommend, "main") as main:
            res = imports.rebuild(log=lambda *w: said.append(" ".join(map(str, w))))
        main.assert_called_once()
        self.assertEqual(res, {"watched": 2, "matched": 1, "looked_up": 1, "unmatched": ["Unknown Home Video"]})
        recs = json.loads(enrich_history.OUT.read_text())
        self.assertEqual({r["key"]: r["sources"] for r in recs}, {"movie:salt clerk": ["nfx"],
                                                                  "movie:unknown home video": ["nfx"]})
        self.assertTrue(said)

    def test_a_recommend_exit_becomes_an_error(self):
        with mock.patch.object(recommend, "main", side_effect=SystemExit("Run fetch_catalog first.")):
            with self.assertRaisesRegex(RuntimeError, "fetch_catalog"):
                imports.rebuild(log=lambda *a: None)


if __name__ == "__main__":
    unittest.main()
