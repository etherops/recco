"""The demo household (scripts/demo.py) and the one switch for where data lives (scripts/paths.py).

The demo is built for real, through demo.build, into a temp folder, with the network refused, and
what the real pipeline wrote there is checked. The household's own data/ and web/data/ are compared
before and after by listing and modification time only; their contents are never read.
"""
import contextlib
import csv
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import demo  # noqa: E402
import jw  # noqa: E402
import serve  # noqa: E402

REAL = [ROOT / "data", ROOT / "web" / "data"]
SERVICES = ("amp", "nfx", "hlu")


def listing():
    """{path: (size, mtime)} for everything under the real data folders, and the names at the
    repository's top level, from stat alone (no file is opened)."""
    out = {}
    for top in REAL:
        if not top.exists():
            out[str(top)] = None
            continue
        for folder, dirs, files in os.walk(top):
            for name in dirs + files:
                st = os.stat(os.path.join(folder, name), follow_symlinks=False)
                out[os.path.join(folder, name)] = (st.st_size if name in files else None, st.st_mtime_ns)
    out["top level"] = sorted(e.name for e in ROOT.iterdir() if e.name != "demo")
    return out


def refuse(*args, **kwargs):
    raise AssertionError("the demo build tried to use the network")


@contextlib.contextmanager
def offline():
    """Every network entry point in this process raises. (The build's own child process refuses the
    network itself: RECCO_OFFLINE and a socket guard.)"""
    with mock.patch.object(jw, "post", refuse), mock.patch.object(urllib.request, "urlopen", refuse), \
            mock.patch.object(socket, "create_connection", refuse), \
            mock.patch.object(socket.socket, "connect", refuse):
        yield


def tree(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def rows(home, code):
    path = home / "data" / "history" / f"{code}.csv"
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def in_home(home, code):
    """Run Python `code` in a child with RECCO_HOME=home and return what it printed, parsed as JSON."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("RECCO_")}
    env.update(RECCO_HOME=str(home), RECCO_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'scripts')!r}]\n" + code],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


class DemoBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.before = listing()
        with offline():
            cls.summary = demo.build(cls.tmp / "one")
            demo.build(cls.tmp / "two")
        cls.after = listing()
        cls.home = cls.tmp / "one"
        cls.recs = json.loads((cls.home / "web-data" / "recs.json").read_text())
        cls.stats = json.loads((cls.home / "web-data" / "stats.json").read_text())
        cls.catalog = json.loads((cls.home / "data" / "catalog.json").read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_nothing_is_written_outside_the_demo_folder(self):
        self.assertEqual(self.before, self.after)

    def test_two_builds_are_identical(self):
        one, two = tree(self.tmp / "one"), tree(self.tmp / "two")
        self.assertEqual(sorted(one), sorted(two))
        for name in one:
            self.assertEqual(one[name], two[name], name)

    def test_the_catalog_is_invented_and_complete(self):
        titles = self.catalog["titles"]
        self.assertTrue(250 <= len(titles) <= 350, len(titles))
        self.assertEqual({t["type"] for t in titles}, {"movie", "tv"})
        years = [t["year"] for t in titles]
        self.assertLess(min(years), 1960)
        self.assertGreaterEqual(max(years), 2026)
        for t in titles:
            self.assertTrue(set(t["genres"]) <= set(jw.GENRES), t["genres"])
            self.assertTrue(3 <= len(t["cast"]) <= 6)
            self.assertTrue(t["services"] or t["extra"] or t["channels"], t["title"])
            self.assertTrue(set(t["services"]) <= set(jw.SERVICES))
            self.assertTrue(set(t["extra"]) <= set(jw.STORES.values()))
            on_channels = [e for es in t["channels"].values() for e in es]
            for e in on_channels:
                self.assertEqual(jw.CHANNELS[e["code"]]["name"], e["name"])
                self.assertIn(e, t["channels"][jw.CHANNELS[e["code"]]["parent"]])
            links = list(t["services"].values()) + [d["url"] for d in t["extra"].values()] + [e["url"] for e in on_channels]
            for link in links:
                self.assertTrue(link.startswith("https://example.com/"), link)
        on = {c for t in titles for c in t["services"]}
        self.assertEqual(on, set(jw.SERVICES))
        channels = {e["code"] for t in titles for es in t["channels"].values() for e in es}
        self.assertEqual(channels, set(demo.DEMO_CHANNELS))
        only = [t for t in titles if t["channels"] and not t["services"] and not t["extra"]]
        self.assertEqual({e["code"] for t in only for es in t["channels"].values() for e in es}, set(demo.DEMO_CHANNELS))
        self.assertLessEqual(len(only), demo.CHANNEL_ONLY * len(demo.DEMO_CHANNELS))
        actors = [a for t in titles for a in t["cast"]]
        self.assertGreater(len(actors), len(set(actors)) * 2)          # actors recur

    def test_every_poster_a_title_points_at_exists(self):
        cards = ([p for s in self.recs["styles"] for p in s["picks"]] + self.recs["heap"] + self.recs["watched"]
                 + self.stats["titles"] + self.catalog["titles"])
        posters = {c["poster"] for c in cards if c.get("id", "").startswith("demo-") or "plays" in c}
        self.assertNotIn(None, posters)
        for url in posters:
            self.assertTrue(url.startswith("data/posters/"), url)
            svg = (self.home / "web-data" / url[len("data/"):]).read_text()
            self.assertTrue(svg.startswith("<svg") and 'viewBox="0 0 200 300"' in svg, url)

    def test_three_services_have_plays(self):
        for code in SERVICES:
            self.assertGreater(len(rows(self.home, code)), 200, code)
        total = sum(len(rows(self.home, c)) for c in SERVICES)
        self.assertTrue(1300 <= total <= 1700, total)

    def test_the_stats_page_counts_back_from_the_demo_day(self):
        self.assertEqual(self.stats["today"], self.stats["built"])
        self.assertRegex(self.stats["today"], r"^2026-12-\d\d$")

    def test_stats_count_every_imported_row(self):
        plays = sum(len(p) for t in self.stats["titles"] for p in t["plays"].values())
        self.assertEqual(plays, sum(len(rows(self.home, c)) for c in SERVICES))
        days = sorted(d for t in self.stats["titles"] for p in t["plays"].values() for d, _ in p)
        self.assertLess(days[-1], demo.TODAY.isoformat())
        self.assertLessEqual(days[0], "2022-01-31")

    def test_series_carry_episode_counts_with_a_mix_of_finished_and_not(self):
        cache = json.loads((self.home / "data" / "episodes.json").read_text())
        self.assertTrue(all(e["at"] == demo.REFRESHED[:10] for e in cache.values()))
        mix = {"full": 0, "mid-season": 0, "later seasons unstarted": 0, "no counts": 0}
        for t in self.stats["titles"]:
            if t["type"] != "tv":
                self.assertNotIn("seasons", t)
                self.assertNotIn("eps", t)
                continue
            self.assertIsInstance(t["seasons"], int)
            if "eps" not in t:
                mix["no counts"] += 1
                continue
            self.assertEqual(len(t["eps"]), t["seasons"])
            seen = {}
            for plays in t["plays"].values():
                for _, label in plays:
                    season, name = label.split(" ", 1)
                    seen.setdefault(int(season[1:]), set()).add(name)
            last = max(seen)
            if all(len(seen.get(int(s), ())) >= n for s, n in t["eps"].items()):
                mix["full"] += 1
            elif len(seen[last]) < t["eps"][str(last)]:
                mix["mid-season"] += 1
            else:
                mix["later seasons unstarted"] += 1
        self.assertGreaterEqual(mix["full"], 5, mix)
        self.assertGreaterEqual(mix["mid-season"], 5, mix)
        self.assertGreaterEqual(mix["later seasons unstarted"], 3, mix)
        self.assertTrue(2 <= mix["no counts"] <= 4, mix)
        self.assertEqual(self.summary["episode_counts"], sum(1 for e in cache.values() if e["seasons"]))

    def test_every_watched_title_was_identified_from_the_catalog(self):
        hist = json.loads((self.home / "data" / "history.json").read_text())
        self.assertTrue(all(r["meta"] for r in hist))
        self.assertFalse((self.home / "data" / "history_lookup.json").exists())   # no search was made

    def test_recs_have_six_styles_with_picks_watched_and_a_heap(self):
        styles = self.recs["styles"]
        self.assertEqual(len(styles), 6)
        watched_style = {w["style"] for w in self.recs["watched"]}
        for s in styles:
            self.assertTrue(8 <= len(s["picks"]) <= 16, (s["id"], len(s["picks"])))
            self.assertTrue(s["read"] and all(p["note"] for p in s["picks"]))
            self.assertIn(s["id"], watched_style)
        extra = [p for s in styles for p in s["picks"] if not p["services"] and p["extra"]]
        self.assertTrue(extra)
        channel = [p for s in styles for p in s["picks"] if not p["services"] and not p["extra"]]
        self.assertTrue(channel and all(p["channels"] for p in channel))      # a channel-only pick is not "gone"
        self.assertTrue(any(not h["services"] and not h["extra"] and h["channels"] for h in self.recs["heap"]))
        styles_src = json.loads((self.home / "data" / "styles.json").read_text())
        srcs = {p["id"]: p.get("src") for s in styles_src for p in s["picks"]}
        self.assertTrue(all(srcs[p["id"]] == "channel" for p in channel))
        self.assertGreater(len(self.recs["heap"]), 20)
        picked = {p["id"] for s in styles for p in s["picks"]}
        seen = {w["id"] for w in self.recs["watched"]}
        self.assertFalse(picked & seen)

    def test_marks_of_every_kind(self):
        marks = json.loads((self.home / "data" / "feedback.json").read_text()).values()
        self.assertIn("liked", marks)
        self.assertIn("nope", marks)
        self.assertIn("seen", marks)
        self.assertTrue(any(isinstance(m, dict) and m["verdict"] == "seen" and m["date"] for m in marks))

    def test_refresh_report(self):
        report = json.loads((self.home / "data" / "refresh.json").read_text())
        self.assertTrue(report["ok"] and report["rebuilt"])
        self.assertEqual(set(report["libraries"]), set(jw.SERVICES) | set(jw.STORES) | set(demo.DEMO_CHANNELS))
        self.assertEqual(report["libraries"]["abb"]["name"], "BritBox channel on Prime")
        self.assertTrue(any(d["added"] for d in report["libraries"].values()))
        self.assertTrue(any(d["retired"] for d in report["libraries"].values()))

    def test_the_import_page_reports_three_histories_and_the_catalog_checks(self):
        status = in_home(self.home, "import json, serve; print(json.dumps(serve.history_status()))")
        by = {p["code"]: p for p in status["providers"]}
        for code in SERVICES:
            self.assertGreater(by[code]["rows"], 200)
            self.assertTrue(by[code]["updates"])
        self.assertEqual(len(by["amp"]["updates"]), 2)
        for code in jw.SERVICES:
            self.assertTrue(by[code]["catalog"], code)
            self.assertTrue(all({"added", "retired", "titles"} <= set(c) for c in by[code]["catalog"]))
        prime = by["amp"]["catalog"][-1]
        self.assertEqual((prime["code"], prime["channels"], prime["store"]), ("amp:channels", True, False))
        self.assertEqual(prime["count"], sum(1 for c in demo.DEMO_CHANNELS if jw.CHANNELS[c]["parent"] == "amp"))
        on_prime = [t for t in self.catalog["titles"] if t["channels"].get("amp")]
        self.assertEqual(prime["titles"], len(on_prime))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_stats_page_finds_the_household_habits(self):
        script = """
const T = require(%s);
const S = JSON.parse(require("fs").readFileSync(%s, "utf8"));
const P = T.prepare(S.titles);
const c = T.compute(P, P.first, P.last);
const rec = Object.fromEntries(c.records.map((r) => [r.id, r]));
console.log(JSON.stringify({
  top: c.rows.slice(0, 5).map((r) => r.t.title), binge: rec.binge && rec.binge.big,
  streak: rec.streak && parseInt(rec.streak.big), again: c.again.length, months: T.history(P, "month").length,
  early: !!rec.early, once: !!rec.once, gap: rec.break && rec.break.big }));
""" % (json.dumps(str(ROOT / "web" / "stats.js")), json.dumps(str(self.home / "web-data" / "stats.json")))
        done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(len(got["top"]), 5)
        self.assertTrue(got["binge"] and int(got["binge"].split()[0]) >= 8, got["binge"])
        self.assertGreaterEqual(got["streak"], 10)
        self.assertGreater(got["again"], 0)
        self.assertGreater(got["months"], 40)
        self.assertTrue(got["early"] and got["once"])
        self.assertIn("month", got["gap"])


class Refusals(unittest.TestCase):
    def test_the_repository_itself_is_refused(self):
        with self.assertRaises(ValueError):
            demo.build(ROOT)

    def test_a_folder_with_data_not_made_by_the_demo_is_left_alone(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "data").mkdir()
        (tmp / "data" / "keep.json").write_text("{}")
        with self.assertRaises(ValueError):
            demo.build(tmp)
        self.assertEqual((tmp / "data" / "keep.json").read_text(), "{}")


class Paths(unittest.TestCase):
    PRINT = ("import json, paths, recommend, stats, history, fetch_catalog, imports, serve\n"
             "print(json.dumps([str(p) for p in (paths.DATA, paths.WEB_DATA, recommend.OUT, stats.OUT, history.HISTORY_DIR,"
             " fetch_catalog.OUT, serve.FEEDBACK, serve.WEB_DATA)]))")

    def test_the_default_is_the_repository_folders(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("RECCO_")}
        done = subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'scripts')!r}]\n" + self.PRINT],
                              cwd=str(ROOT), env=dict(env, PYTHONDONTWRITEBYTECODE="1"), capture_output=True, text=True, timeout=60)
        data, web = ROOT / "data", ROOT / "web" / "data"
        self.assertEqual(json.loads(done.stdout), [str(p) for p in (data, web, web / "recs.json", web / "stats.json",
                                                                    data / "history", data / "catalog.json",
                                                                    data / "feedback.json", web)])

    def test_recco_home_moves_everything(self):
        home = pathlib.Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        data, web = home / "data", home / "web-data"
        self.assertEqual(in_home(home, self.PRINT), [str(p) for p in (data, web, web / "recs.json", web / "stats.json",
                                                                      data / "history", data / "catalog.json",
                                                                      data / "feedback.json", web)])
        self.assertEqual(list(home.iterdir()), [])                     # finding the folders writes nothing

    def test_the_server_serves_data_from_the_web_data_folder(self):
        handler = serve.Handler.__new__(serve.Handler)
        handler.directory = str(ROOT / "web")
        other = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        with mock.patch.object(serve, "WEB_DATA", other):
            self.assertEqual(handler.translate_path("/data/recs.json?x=1"), str(other / "recs.json"))
            self.assertEqual(handler.translate_path("/data/posters/a.svg"), str(other / "posters" / "a.svg"))
            self.assertEqual(handler.translate_path("/data/../../etc/passwd"), str(ROOT / "web" / "etc" / "passwd"))
            self.assertEqual(handler.translate_path("/x/../data/recs.json"), str(other / "recs.json"))
            self.assertEqual(handler.translate_path("/index.html"), str(ROOT / "web" / "index.html"))
        self.assertEqual(handler.directory, str(ROOT / "web"))


if __name__ == "__main__":
    unittest.main()
