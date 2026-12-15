"""Episode counts a season: jw.episode_counts, scripts/episodes.py and what stats.py passes on.

Run with: python3 -m unittest discover tests. No request leaves the machine: urlopen or the
fetch function is replaced in every test. All titles here are invented.
"""
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import episodes  # noqa: E402
import history  # noqa: E402
import jw  # noqa: E402
import stats  # noqa: E402

TODAY = "2026-12-15"


class Answer:
    """What urlopen hands back: a context manager with read()."""

    def __init__(self, payload):
        self.body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


def answering(payload, sent=None):
    def urlopen(req, timeout=None):
        if sent is not None:
            sent.append(json.loads(req.data))
        return Answer(payload)
    return urlopen


class EpisodeCounts(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(jw, "OFFLINE", False), mock.patch.object(jw, "REQUESTS", 0),
                  mock.patch.object(jw, "CEILING", None)):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, payload, sent=None):
        with mock.patch("urllib.request.urlopen", side_effect=answering(payload, sent)):
            return jw.episode_counts("ts900001")

    def test_seasons_by_number_without_specials_or_empty_seasons(self):
        sent = []
        got = self.ask({"data": {"node": {"seasons": [
            {"totalEpisodeCount": 8, "content": {"seasonNumber": 2}},
            {"totalEpisodeCount": 3, "content": {"seasonNumber": 0}},      # specials
            {"totalEpisodeCount": 10, "content": {"seasonNumber": 1}},
            {"totalEpisodeCount": 0, "content": {"seasonNumber": 3}},      # announced, nothing yet
            {"totalEpisodeCount": 6, "content": None},
            {"totalEpisodeCount": None, "content": {"seasonNumber": 4}},
        ]}}}, sent)
        self.assertEqual(got, {1: 10, 2: 8})
        self.assertEqual(list(got), [1, 2])
        # Only the public title id goes out, through jw.post, counted.
        self.assertEqual(sent[0]["variables"], {"id": "ts900001", "country": "US", "language": "en"})
        self.assertIn("seasons", sent[0]["query"])
        self.assertEqual(jw.REQUESTS, 1)

    def test_nothing_back_is_an_empty_dict(self):
        self.assertEqual(self.ask({"data": {"node": {}}}), {})            # a film id
        self.assertEqual(self.ask({"data": {"node": None}}), {})          # an unknown id
        self.assertEqual(self.ask({"data": {"node": {"seasons": []}}}), {})

    def test_offline_and_the_ceiling_are_respected(self):
        with mock.patch.object(jw, "OFFLINE", True), mock.patch("urllib.request.urlopen") as u:
            with self.assertRaises(OSError):
                jw.episode_counts("ts900001")
            u.assert_not_called()
        with mock.patch.object(jw, "CEILING", 0), mock.patch("urllib.request.urlopen") as u:
            with self.assertRaises(jw.OverBudget):
                jw.episode_counts("ts900001")
            u.assert_not_called()

    def test_a_refusal_is_not_retried(self):
        refused = urllib.error.HTTPError("u", 429, "Too Many", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=refused) as u:
            with self.assertRaises(urllib.error.HTTPError):
                jw.episode_counts("ts900001")
        self.assertEqual(u.call_count, 1)


def show(tid, last, key=None):
    return {"key": key or f"tv:{tid}", "type": "tv", "name": tid, "last": last, "meta": {"id": tid}}


class Update(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        for p in (mock.patch.multiple(episodes, HISTORY=self.dir / "history.json",
                                      OUT=self.dir / "episodes.json", PAUSE=0),
                  mock.patch.dict(os.environ, {"RECCO_NOW": TODAY})):
            p.start()
            self.addCleanup(p.stop)
        self.records = [
            show("ts-stale-recent", "2026-11-01"),
            show("ts-missing", "2019-05-01"),
            {"key": "movie:x", "type": "movie", "name": "x", "last": "2026-12-01", "meta": {"id": "tm-film"}},
            {"key": "tv:unmatched", "type": "tv", "name": "y", "last": "2026-12-01", "meta": {}},
            show("ts-stale-older-check", "2026-03-01"),
            show("ts-stale-but-not-watched-lately", "2024-01-01"),
            show("ts-fresh", "2026-12-10"),
            show("ts-missing-2", "2026-12-12"),
        ]
        (self.dir / "history.json").write_text(json.dumps(self.records))
        self.cache({
            "ts-stale-recent": {"at": "2026-10-01", "seasons": {"1": 6}},
            "ts-stale-older-check": {"at": "2026-09-01", "seasons": {"1": 6}},
            "ts-stale-but-not-watched-lately": {"at": "2025-01-01", "seasons": {"1": 6}},
            "ts-fresh": {"at": "2026-12-01", "seasons": {"1": 6}},
        })

    def cache(self, data=None):
        path = self.dir / "episodes.json"
        if data is not None:
            path.write_text(json.dumps(data))
        return json.loads(path.read_text())

    def test_order_missing_first_then_stale_recently_watched_oldest_check_first(self):
        asked = []
        result = episodes.update(10, lambda tid: asked.append(tid) or {1: 5})
        self.assertEqual(asked, ["ts-missing", "ts-missing-2", "ts-stale-older-check", "ts-stale-recent"])
        self.assertEqual(result, {"fetched": 4, "found": 4, "empty": 0, "error": None})
        saved = self.cache()
        self.assertEqual(saved["ts-missing"], {"at": TODAY, "seasons": {"1": 5}})
        self.assertEqual(saved["ts-fresh"]["at"], "2026-12-01")
        self.assertEqual(saved["ts-stale-but-not-watched-lately"]["at"], "2025-01-01")
        self.assertNotIn("tm-film", saved)
        # Everything is fresh now: a second run asks nothing.
        self.assertEqual(episodes.update(10, lambda tid: self.fail(tid))["fetched"], 0)

    def test_the_limit(self):
        asked = []
        episodes.update(2, lambda tid: asked.append(tid) or {1: 5})
        self.assertEqual(asked, ["ts-missing", "ts-missing-2"])
        self.assertEqual(episodes.update(0, lambda tid: self.fail(tid))["fetched"], 0)

    def test_the_limit_counts_requests_so_a_retry_cannot_pass_it(self):
        # The first request fails and jw.post would try again: with a limit of one, it may not.
        calls = []

        def urlopen(req, timeout=None):
            calls.append(1)
            raise OSError("the line dropped")
        with mock.patch.object(jw, "OFFLINE", False), mock.patch.object(jw, "REQUESTS", 0), \
                mock.patch.object(jw, "CEILING", None), mock.patch("time.sleep"), \
                mock.patch("urllib.request.urlopen", side_effect=urlopen):
            result = episodes.update(1)
            self.assertEqual((len(calls), jw.REQUESTS, jw.CEILING), (1, 1, None))
        self.assertEqual(result, {"fetched": 0, "found": 0, "empty": 0, "error": None})
        self.assertNotIn("ts-missing", self.cache())      # no answer: asked again next time

    def test_a_ceiling_set_by_the_caller_still_holds_and_is_put_back(self):
        with mock.patch.object(jw, "OFFLINE", False), mock.patch.object(jw, "REQUESTS", 5), \
                mock.patch.object(jw, "CEILING", 6), \
                mock.patch("urllib.request.urlopen", side_effect=answering({"data": {"node": {"seasons": []}}})) as sent:
            result = episodes.update(10)
            self.assertEqual((sent.call_count, jw.REQUESTS, jw.CEILING), (1, 6, 6))
        self.assertEqual((result["fetched"], bool(result["error"])), (1, True))

    def test_each_answer_is_saved_before_the_next_request(self):
        on_disk = []

        def fetch(tid):
            path = self.dir / "episodes.json"
            on_disk.append(sorted(k for k in json.loads(path.read_text()) if k.startswith("ts-missing")))
            return {1: 4, 2: 9}
        episodes.update(3, fetch)
        self.assertEqual(on_disk, [[], ["ts-missing"], ["ts-missing", "ts-missing-2"]])
        self.assertEqual(self.cache()["ts-missing-2"]["seasons"], {"1": 4, "2": 9})

    def test_nothing_back_is_kept_empty_and_not_asked_again_for_a_month(self):
        result = episodes.update(1, lambda tid: {})
        self.assertEqual((result["found"], result["empty"]), (0, 1))
        self.assertEqual(self.cache()["ts-missing"], {"at": TODAY, "seasons": {}})
        self.assertNotIn("ts-missing", episodes.due(self.records, self.cache()))

    def test_a_refusal_stops_the_run_with_what_was_saved(self):
        asked = []

        def fetch(tid):
            asked.append(tid)
            if len(asked) == 2:
                raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
            return {1: 7}
        result = episodes.update(10, fetch)
        self.assertEqual(len(asked), 2)
        self.assertIn("403", result["error"])
        self.assertEqual(result["fetched"], 1)
        saved = self.cache()
        self.assertEqual(saved["ts-missing"]["seasons"], {"1": 7})
        self.assertNotIn("ts-missing-2", saved)

    def test_offline_stops_the_run_too(self):
        with mock.patch.object(jw, "OFFLINE", True):
            result = episodes.update(10)
        self.assertEqual(result["fetched"], 0)
        self.assertIn("offline", result["error"])

    def test_command_line_prints_one_line(self):
        out = io.StringIO()
        with mock.patch.object(jw, "episode_counts", return_value={1: 3}) as ec, contextlib.redirect_stdout(out):
            status = episodes.main(["--limit", "1"])
        self.assertEqual(status, 0)
        ec.assert_called_once_with("ts-missing")
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertIn("1 series asked", out.getvalue())


class StatsPassThrough(unittest.TestCase):
    """stats.build adds "seasons" and "eps" to a series when they are known."""

    def build(self, metas, cache):
        rows, records = [], []
        for i, (name, meta) in enumerate(metas):
            kind = "Movie" if meta.get("type") == "movie" else "Series"
            title = name if kind == "Movie" else f"{name} Season 1"
            key = history.fold(kind, title)[0]
            rows.append(("2026-0%d-01" % (i + 1), kind, title, "" if kind == "Movie" else "Episode 1: Pilot"))
            records.append({"key": key, "type": "movie" if kind == "Movie" else "tv", "name": name, "meta": meta})
        out = stats.build(records, {"amp": rows}, cache)
        return {t["title"]: t for t in out["titles"]}

    def test_known_counts_pass_through_and_unknown_are_left_out(self):
        got = self.build([
            ("Harbour Lights", {"id": "ts1", "title": "Harbour Lights", "seasons": 3}),
            ("Copper Hollow", {"id": "ts2", "title": "Copper Hollow", "seasons": 2}),
            ("Fennick Road", {"id": "ts3", "title": "Fennick Road"}),
            ("Unknown Show", {}),
            ("The Glass Orchard", {"id": "tm4", "title": "The Glass Orchard", "type": "movie", "seasons": None}),
        ], {"ts1": {"at": TODAY, "seasons": {"1": 10, "2": 8, "3": 6}},
            "ts2": {"at": TODAY, "seasons": {}},
            "tm4": {"at": TODAY, "seasons": {"1": 1}}})
        self.assertEqual(got["Harbour Lights"]["seasons"], 3)
        self.assertEqual(got["Harbour Lights"]["eps"], {"1": 10, "2": 8, "3": 6})
        self.assertEqual(got["Copper Hollow"]["seasons"], 2)
        self.assertNotIn("eps", got["Copper Hollow"])           # came back empty
        for name in ("Fennick Road", "Unknown Show", "The Glass Orchard"):
            self.assertNotIn("seasons", got[name], name)
            self.assertNotIn("eps", got[name], name)

    def test_no_episode_file_is_fine(self):
        got = self.build([("Harbour Lights", {"id": "ts1", "title": "Harbour Lights", "seasons": 3})], None)
        self.assertEqual(got["Harbour Lights"]["seasons"], 3)
        self.assertNotIn("eps", got["Harbour Lights"])


if __name__ == "__main__":
    unittest.main()
