"""Run with: python3 -m unittest discover tests"""
import contextlib
import io
import json
import os
import pathlib
import plistlib
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import episodes  # noqa: E402
import fetch_catalog  # noqa: E402
import jw  # noqa: E402
import recommend  # noqa: E402
import refresh  # noqa: E402
import schedule  # noqa: E402


def rec(tid, title, year=2020, services=None, extra=None):
    return {"id": tid, "type": "movie", "title": title, "year": year, "genres": [], "rating": "",
            "services": services or {}, "extra": extra or {}}


NFX = {"nfx": "https://n"}
HLU = {"hlu": "https://h"}
AMP_BUY = {"amp": {"url": "https://a", "buy": 9.99}}


class TempData(unittest.TestCase):
    """Points every path the refresh touches at a temp directory and fakes the network."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        for target, value in (
            (fetch_catalog, {"OUT": self.dir / "catalog.json", "PAUSE": 0}),
            (refresh, {"STYLES": self.dir / "styles.json", "LOCK": self.dir / "refresh.lock",
                       "REPORT": self.dir / "refresh.json", "LOG": self.dir / "refresh.log"}),
            (recommend, {"DATA": self.dir, "OUT": self.dir / "recs.json"}),
            (episodes, {"HISTORY": self.dir / "history.json", "OUT": self.dir / "episodes.json",
                        "PAUSE": 0}),
        ):
            p = mock.patch.multiple(target, **value)
            p.start()
            self.addCleanup(p.stop)
        self.rebuild = mock.patch.object(recommend, "main").start()
        self.lookup = mock.patch.object(jw, "title", return_value=None).start()
        self.counts = mock.patch.object(jw, "episode_counts", return_value={}).start()
        self.addCleanup(mock.patch.stopall)

    def catalog(self, titles=None):
        if titles is not None:
            (self.dir / "catalog.json").write_text(json.dumps({"titles": titles, "fetched": {}}))
        return {t["id"]: t for t in json.loads((self.dir / "catalog.json").read_text())["titles"]}

    def styles(self, picks):
        (self.dir / "styles.json").write_text(json.dumps(
            [{"id": "s1", "name": "Style", "read": "", "picks": picks}]))

    def run_refresh(self, codes, downloads):
        def fake(code):
            got = downloads[code]
            if isinstance(got, Exception):
                raise got
            return {r["id"]: r for r in got}
        with mock.patch.object(fetch_catalog, "fetch_service", side_effect=fake), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = refresh.main(codes)
        return status, json.loads((self.dir / "refresh.json").read_text())


class CatalogRuns(TempData):
    """Each finished download leaves a note for the Import page: when, how many titles, how many came and went."""

    def test_a_download_is_noted_with_what_came_and_went(self):
        self.catalog([rec("a", "A", services=NFX), rec("b", "B", services=NFX), rec("h", "H", services=HLU)])
        self.assertEqual(fetch_catalog.runs(), {})
        self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX), rec("c", "C", services=NFX), rec("d", "D", services=NFX)]})
        runs = fetch_catalog.runs()
        self.assertEqual(list(runs), ["nfx"])
        self.assertEqual((runs["nfx"]["titles"], runs["nfx"]["added"], runs["nfx"]["retired"]), (3, 2, 1))
        self.assertRegex(runs["nfx"]["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertEqual(fetch_catalog.runs_path().parent, self.dir)

    def test_a_refused_download_leaves_the_last_note(self):
        self.catalog([rec("a", "A", services=NFX)])
        self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX), rec("c", "C", services=NFX)]})
        first = fetch_catalog.runs()["nfx"]
        self.run_refresh(["nfx"], {"nfx": urllib.error.HTTPError("u", 403, "Forbidden", None, None)})
        self.assertEqual(fetch_catalog.runs()["nfx"], first)


class Diff(unittest.TestCase):
    def test_service_library(self):
        before = refresh.snapshot([rec("a", "A", services=NFX), rec("b", "B", 1999, services=NFX)], ["nfx"])
        d = refresh.diff(before["nfx"], [rec("a", "A", services=NFX), rec("c", "C", 2024, services=NFX)], "nfx")
        self.assertEqual((d["before"], d["after"], d["added"], d["retired"]), (2, 2, 1, 1))
        self.assertEqual(d["added_titles"], ["C (2024)"])
        self.assertEqual(d["retired_titles"], ["B (1999)"])
        self.assertEqual(d["name"], "Netflix")

    def test_store_library_looks_at_extra_only(self):
        before = refresh.snapshot([rec("a", "A", services={"amp": "u"}), rec("b", "B", extra=AMP_BUY)], ["amz"])
        self.assertEqual(set(before["amz"]), {"b"})
        after = [rec("a", "A", services={"amp": "u"}, extra=AMP_BUY), rec("b", "B", services={"amp": "u"})]
        d = refresh.diff(before["amz"], after, "amz")
        self.assertEqual((d["added_titles"], d["retired_titles"]), (["A (2020)"], ["B (2020)"]))

    def test_lists_are_capped(self):
        after = [rec(str(i), f"T{i}", services=NFX) for i in range(refresh.SHOW + 5)]
        d = refresh.diff({}, after, "nfx")
        self.assertEqual(d["added"], refresh.SHOW + 5)
        self.assertEqual(len(d["added_titles"]), refresh.SHOW)

    def test_summary_line(self):
        report = {"finished": "2026-12-15T04:15:00", "libraries": {"nfx": {"added": 3, "retired": 1}},
                  "picks_rescued": [], "picks_gone": ["S: X"], "rebuilt": True, "error": "boom"}
        self.assertEqual(refresh.summary_line(report), "2026-12-15T04:15:00 nfx +3/-1 picks gone 1 error: boom")


class PicksToRescue(unittest.TestCase):
    def test_only_id_picks_that_are_no_longer_offered(self):
        styles = [{"picks": [{"id": "on"}, {"id": "gone"}, {"id": "bare"}, {"find": ["movie", "X", 2000]},
                             {"id": "gone"}]}]
        titles = [rec("on", "On", extra=AMP_BUY), rec("bare", "Bare")]
        self.assertEqual(refresh.picks_to_rescue(styles, titles), ["gone", "bare"])

    def test_lookups_are_capped_and_stop_on_refusal(self):
        calls = []

        def lookup(tid):
            calls.append(tid)
            if tid == "3":
                raise urllib.error.HTTPError("u", 403, "no", {}, None)
            return rec(tid, tid, services=NFX)
        with mock.patch.object(fetch_catalog, "PAUSE", 0):
            found, err = refresh.rescue([str(i) for i in range(10)], lookup)
        self.assertEqual([r["id"] for r in found], ["0", "1", "2"])
        self.assertIn("403", err)
        with mock.patch.object(fetch_catalog, "PAUSE", 0):
            found, err = refresh.rescue([str(i) for i in range(100, 300)], lambda t: None)
        self.assertEqual((found, err), ([], None))
        with mock.patch.object(fetch_catalog, "PAUSE", 0), mock.patch.object(jw, "title") as jt:
            jt.return_value = None
            refresh.rescue([str(i) for i in range(100, 300)])
        self.assertEqual(jt.call_count, refresh.RESCUE_CAP)


class FullRun(TempData):
    def test_new_retired_and_kept_elsewhere(self):
        self.catalog([rec("a", "A", services=NFX), rec("b", "B", services={**NFX, **HLU}),
                      rec("c", "C", services=NFX), rec("d", "D", extra=AMP_BUY)])
        status, report = self.run_refresh(["nfx", "amz"], {
            "nfx": [rec("a", "A", services=NFX), rec("e", "E", 2026, services=NFX)],
            "amz": [rec("d", "D", extra=AMP_BUY), rec("f", "F", extra=AMP_BUY)],
        })
        self.assertEqual(status, 0)
        cat = self.catalog()
        self.assertEqual(set(cat), {"a", "b", "d", "e", "f"})
        self.assertEqual(cat["b"]["services"], HLU)
        nfx = report["libraries"]["nfx"]
        self.assertEqual((nfx["added"], nfx["retired"]), (1, 2))
        self.assertEqual(nfx["added_titles"], ["E (2026)"])
        self.assertEqual(nfx["retired_titles"], ["B (2020)", "C (2020)"])
        self.assertEqual(report["libraries"]["amz"]["added_titles"], ["F (2020)"])
        self.assertTrue(report["ok"])
        self.assertTrue(report["rebuilt"])
        self.assertIsNone(report["error"])
        self.rebuild.assert_called_once()
        log = (self.dir / "refresh.log").read_text().splitlines()
        self.assertEqual(len(log), 1)
        self.assertIn("nfx +1/-2 amz +1/-0", log[0])
        self.assertFalse((self.dir / "refresh.lock").exists())

        self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX), rec("e", "E", services=NFX)]})
        self.assertEqual(len((self.dir / "refresh.log").read_text().splitlines()), 2)

    def test_failure_keeps_earlier_libraries(self):
        self.catalog([rec("a", "A", services=NFX), rec("h", "H", services=HLU)])
        refused = urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
        status, report = self.run_refresh(["nfx", "hlu", "amz"], {
            "nfx": [rec("a", "A", services=NFX), rec("n", "N", services=NFX)],
            "hlu": refused, "amz": [rec("x", "X", extra=AMP_BUY)],
        })
        self.assertEqual(status, 1)
        self.assertFalse(report["ok"])
        self.assertIn("HTTP 403", report["error"])
        self.assertEqual(list(report["libraries"]), ["nfx"])
        self.assertEqual(set(self.catalog()), {"a", "h", "n"})
        self.assertTrue(report["rebuilt"])
        self.assertIn("error:", (self.dir / "refresh.log").read_text())

    def test_episode_counts_are_fetched_within_the_budget_and_reported(self):
        self.catalog([rec("a", "A", services=NFX)])
        (self.dir / "history.json").write_text(json.dumps(
            [{"key": f"tv:s{i}", "type": "tv", "name": f"S{i}", "last": "2026-12-01", "meta": {"id": f"ts{i}"}}
             for i in range(5)]))
        self.counts.return_value = {1: 6}
        with mock.patch.object(refresh, "EPISODE_BUDGET", 3):
            status, report = self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX)]})
        self.assertEqual(status, 0)
        self.assertEqual(report["episodes"], 3)
        self.assertEqual(self.counts.call_count, 3)
        self.assertEqual(len(json.loads((self.dir / "episodes.json").read_text())), 3)
        self.assertIn(" episodes 3", (self.dir / "refresh.log").read_text())

    def test_episode_counts_failing_does_not_stop_the_rebuild(self):
        self.catalog([rec("a", "A", services=NFX)])
        with mock.patch.object(episodes, "update", side_effect=ValueError("bad file")):
            status, report = self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX)]})
        self.assertTrue(report["rebuilt"])
        self.rebuild.assert_called_once()
        self.assertIn("episode counts failed (bad file)", report["error"])
        self.assertFalse(report["ok"])
        self.assertEqual(report["episodes"], 0)

    def test_a_refused_episode_lookup_is_reported_and_the_rebuild_still_runs(self):
        self.catalog([rec("a", "A", services=NFX)])
        (self.dir / "history.json").write_text(json.dumps(
            [{"key": "tv:s", "type": "tv", "name": "S", "last": "2026-12-01", "meta": {"id": "ts1"}}]))
        self.counts.side_effect = urllib.error.HTTPError("u", 429, "Too Many", {}, None)
        status, report = self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX)]})
        self.assertIn("HTTP 429", report["error"])
        self.assertTrue(report["rebuilt"])
        self.assertNotIn(" episodes ", (self.dir / "refresh.log").read_text())

    def test_nothing_finished_skips_rebuild(self):
        self.catalog([rec("a", "A", services=NFX)])
        status, report = self.run_refresh(["nfx"], {"nfx": urllib.error.HTTPError("u", 403, "no", {}, None)})
        self.assertEqual(status, 1)
        self.assertFalse(report["rebuilt"])
        self.rebuild.assert_not_called()
        self.assertIn("not rebuilt", (self.dir / "refresh.log").read_text())

    def test_unknown_code_downloads_nothing(self):
        self.catalog([rec("a", "A", services=NFX)])
        status, report = self.run_refresh(["nfx", "zzz"], {})
        self.assertEqual(status, 1)
        self.assertIn("zzz", report["error"])
        self.lookup.assert_not_called()

    def test_pick_rescued_from_store_sample_and_gone_pick_reported(self):
        self.catalog([rec("d", "D", extra=AMP_BUY), rec("g", "G", extra=AMP_BUY), rec("k", "K", extra=AMP_BUY)])
        self.styles([{"id": "d", "title": "D", "note": ""}, {"id": "g", "title": "G", "note": ""},
                     {"id": "k", "title": "K", "note": ""}])
        source = {"d": rec("d", "D", 2001, extra=AMP_BUY), "g": rec("g", "G")}
        self.lookup.side_effect = source.get
        sample = [rec(t, t.upper(), extra=AMP_BUY) for t in ("k", "m", "n")]
        status, report = self.run_refresh(["amz"], {"amz": sample})
        self.assertEqual(status, 0)
        self.assertEqual(sorted(c.args[0] for c in self.lookup.call_args_list), ["d", "g"])
        self.assertEqual(report["picks_rescued"], ["D (2001)"])
        self.assertEqual(report["picks_gone"], ["Style: G"])
        self.assertEqual(set(self.catalog()), {"d", "k", "m", "n"})
        self.assertEqual(self.catalog()["d"]["extra"], AMP_BUY)


class Lock(TempData):
    def test_live_holder_blocks_the_run(self):
        self.catalog([rec("a", "A", services=NFX)])
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        (self.dir / "refresh.lock").write_text(str(holder.pid))
        with mock.patch.object(fetch_catalog, "fetch_service") as fs, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(refresh.main(["nfx"]), 1)
        fs.assert_not_called()
        self.assertIn(str(holder.pid), err.getvalue())
        self.assertFalse((self.dir / "refresh.json").exists())
        self.assertEqual((self.dir / "refresh.lock").read_text(), str(holder.pid))

    def test_stale_lock_is_replaced_and_released(self):
        self.catalog([rec("a", "A", services=NFX)])
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        (self.dir / "refresh.lock").write_text(str(dead.pid))
        status, _ = self.run_refresh(["nfx"], {"nfx": [rec("a", "A", services=NFX)]})
        self.assertEqual(status, 0)
        self.assertFalse((self.dir / "refresh.lock").exists())

    def test_released_when_the_run_raises(self):
        with self.assertRaises(RuntimeError):
            with refresh.lock(self.dir / "refresh.lock"):
                self.assertEqual((self.dir / "refresh.lock").read_text(), str(os.getpid()))
                raise RuntimeError
        self.assertFalse((self.dir / "refresh.lock").exists())


class Schedule(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.calls = []
        for p in (mock.patch.object(schedule, "PLIST", self.dir / "LaunchAgents" / "com.recco.refresh.plist"),
                  mock.patch.object(schedule, "OUT_LOG", self.dir / "refresh.out.log"),
                  mock.patch.object(schedule, "REPORT", self.dir / "refresh.json"),
                  mock.patch.object(schedule, "launchctl", side_effect=self.fake_launchctl)):
            p.start()
            self.addCleanup(p.stop)

    def fake_launchctl(self, *args):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    def test_plist(self):
        job = schedule.plist(1, 4, 15)
        self.assertEqual(job["Label"], "com.recco.refresh")
        self.assertEqual(job["StartCalendarInterval"], {"Weekday": 1, "Hour": 4, "Minute": 15})
        exe, script = job["ProgramArguments"]
        self.assertTrue(os.path.isabs(exe))
        self.assertEqual(script, str(schedule.ROOT / "scripts" / "refresh.py"))
        self.assertTrue(pathlib.Path(script).exists())
        self.assertEqual(job["WorkingDirectory"], str(schedule.ROOT))
        self.assertEqual(job["StandardOutPath"], job["StandardErrorPath"])
        self.assertIs(job["RunAtLoad"], False)
        self.assertEqual(job["ProcessType"], "Background")
        self.assertEqual(schedule.plist(), job)

    def test_validation(self):
        for args in ((8, 4, 15), (-1, 4, 15), (1, 24, 0), (1, 4, 60), (1, "4", 0), (True, 4, 0)):
            with self.assertRaises(ValueError, msg=args):
                schedule.validate(*args)
        schedule.validate(0, 0, 0)
        schedule.validate(7, 23, 59)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(schedule.main(["install", "--hour", "25"]), 1)
        self.assertFalse(schedule.PLIST.exists())
        self.assertEqual(self.calls, [])

    def test_install_status_uninstall(self):
        self.assertEqual(schedule.install(3, 5, 0), "Wednesday 05:00")
        job = plistlib.loads(schedule.PLIST.read_bytes())
        self.assertEqual(job, schedule.plist(3, 5, 0))
        target = f"gui/{os.getuid()}"
        self.assertEqual(self.calls, [("bootout", f"{target}/com.recco.refresh"),
                                      ("bootstrap", target, str(schedule.PLIST))])

        schedule.REPORT.write_text(json.dumps({"started": "s", "finished": "f", "ok": False, "error": "HTTP 403",
                                               "libraries": {"nfx": {"added": 2, "retired": 1}}}))
        text = schedule.status()
        self.assertIn("Wednesday 05:00", text)
        self.assertIn("nfx +2/-1", text)
        self.assertIn("HTTP 403", text)

        self.calls.clear()
        schedule.uninstall()
        self.assertFalse(schedule.PLIST.exists())
        self.assertEqual(self.calls, [("bootout", f"{target}/com.recco.refresh")])
        self.assertIn("not installed", schedule.status())

    def test_bootstrap_failure_is_reported(self):
        schedule.launchctl.side_effect = lambda *a: subprocess.CompletedProcess(a, 5, "", "Input/output error")
        with self.assertRaises(RuntimeError):
            schedule.install()

    def test_run_kicks_the_job(self):
        schedule.run()
        self.assertEqual(self.calls, [("kickstart", f"gui/{os.getuid()}/com.recco.refresh")])


if __name__ == "__main__":
    unittest.main()
