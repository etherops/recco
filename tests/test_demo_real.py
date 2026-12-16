"""The demo household built on titles from a catalog file (scripts/demo.py --real).

Invented data only: the catalog handed to real mode is the invented one that the default build
writes (<folder>/data/catalog.json). No real title appears here, and the household's own data/ and
web/data/ are only listed by stat, never opened.
"""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(HERE))
import demo  # noqa: E402
from test_demo import SERVICES, listing, offline, rows, tree  # noqa: E402

# sha256 of what the default build writes itself (the four uploaded exports, styles, marks,
# episode counts and the catalog), taken before real mode was added. If a deliberate change to the
# invented household moves it, update it here.
DEFAULT_INPUTS = "e7e1e6acc0e0e7e1dfca0d164117d2d9c589ed697173b27d7f47a65121c8b91a"


def released(t):
    return t.get("released") or f"{t['year']}-01-01"


class RealBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.before = listing()
        with offline():
            demo.build(cls.tmp / "invented")
            cls.source = cls.tmp / "invented" / "data" / "catalog.json"
            cls.summary = demo.build(cls.tmp / "one", catalog=cls.source)
            demo.build(cls.tmp / "two", catalog=cls.source)
        cls.after = listing()
        cls.home = cls.tmp / "one"
        cls.given = {t["id"]: t for t in json.loads(cls.source.read_text())["titles"]}
        cls.catalog = json.loads((cls.home / "data" / "catalog.json").read_text())
        cls.recs = json.loads((cls.home / "web-data" / "recs.json").read_text())
        cls.stats = json.loads((cls.home / "web-data" / "stats.json").read_text())
        cls.hist = json.loads((cls.home / "data" / "history.json").read_text())
        cls.styles = json.loads((cls.home / "data" / "styles.json").read_text())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_default_build_is_unchanged(self):
        data = self.tmp / "invented" / "data"
        files = sorted((data / "history" / "raw").iterdir()) + [data / n for n in
                                                                 ("styles.json", "feedback.json", "episodes.json", "catalog.json")]
        digest = hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()
        self.assertEqual(digest, DEFAULT_INPUTS)
        self.assertTrue((self.tmp / "invented" / "web-data" / "posters").is_dir())

    def test_nothing_is_written_outside_the_demo_folders(self):
        self.assertEqual(self.before, self.after)

    def test_two_builds_from_one_catalog_are_identical(self):
        one, two = tree(self.tmp / "one"), tree(self.tmp / "two")
        self.assertEqual(sorted(one), sorted(two))
        for name in one:
            self.assertEqual(one[name], two[name], name)

    def test_every_title_is_a_record_of_the_catalog_as_it_was(self):
        titles = self.catalog["titles"]
        self.assertGreater(len(titles), 200)
        for t in titles:
            self.assertIn(t["id"], self.given)
            self.assertEqual(t, self.given[t["id"]])          # title, poster, offers: nothing rewritten
            self.assertTrue(t["poster"] and t["runtime"] and t["genres"] and t["year"], t["id"])
        self.assertEqual({t["type"] for t in titles}, {"movie", "tv"})
        self.assertFalse((self.home / "web-data" / "posters").exists())     # no posters drawn
        self.assertEqual(self.summary["mode"], "real")
        self.assertIn("real titles", self.catalog["source"])

    def test_no_play_comes_before_its_title_came_out(self):
        n = 0
        for t in self.stats["titles"]:
            for plays in t["plays"].values():
                for day, _ in plays:
                    self.assertGreaterEqual(day, released(t), t["title"])
                    n += 1
        self.assertGreater(n, 1000)

    def test_plays_are_on_a_service_that_includes_the_title(self):
        on = sum(1 for r in self.hist for s in r["sources"] if s in (r["meta"].get("services") or {}))
        total = sum(len(r["sources"]) for r in self.hist)
        self.assertGreaterEqual(on / total, 0.9, (on, total))
        for code in SERVICES:
            self.assertGreater(len(rows(self.home, code)), 100, code)

    def test_the_six_styles_have_picks_and_watched_titles(self):
        self.assertEqual([s["id"] for s in self.styles], [s for s, _, _ in demo.STYLES])
        names = {t["title"] for t in self.catalog["titles"]}
        for s in self.styles:
            self.assertGreaterEqual(len(s["picks"]), 8, s["id"])
            self.assertTrue(s["watched"], s["id"])
            for p in s["picks"]:
                self.assertIn(p["title"], names)
                self.assertTrue(p["note"])
        self.assertEqual(len(self.recs["styles"]), 6)
        picked = {p["id"] for s in self.recs["styles"] for p in s["picks"]}
        self.assertFalse(picked & {w["id"] for w in self.recs["watched"]})

    def test_the_stats_and_history_are_built(self):
        self.assertTrue(all(r["meta"] for r in self.hist))
        self.assertFalse((self.home / "data" / "history_lookup.json").exists())
        plays = sum(len(p) for t in self.stats["titles"] for p in t["plays"].values())
        self.assertEqual(plays, sum(len(rows(self.home, c)) for c in SERVICES))
        self.assertEqual(self.stats["today"], self.stats["built"])
        days = sorted(d for t in self.stats["titles"] for p in t["plays"].values() for d, _ in p)
        self.assertLess(days[-1], demo.TODAY.isoformat())
        self.assertTrue(any(t["type"] == "tv" and "eps" in t for t in self.stats["titles"]))
        report = json.loads((self.home / "data" / "refresh.json").read_text())
        self.assertTrue(report["ok"])


class RealRefusals(unittest.TestCase):
    def run_demo(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("RECCO_")}
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "demo.py")] + [str(a) for a in args],
                              env=dict(env, PYTHONDONTWRITEBYTECODE="1"), capture_output=True, text=True, timeout=60)

    def test_a_missing_or_unreadable_catalog_is_refused(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "broken.json").write_text("{not json")
        (tmp / "empty.json").write_text('{"titles": []}')
        for name in ("missing.json", "broken.json", "empty.json"):
            out = tmp / "out"
            done = self.run_demo("--real", out, "--catalog", tmp / name)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
            self.assertIn("python3 scripts/fetch_catalog.py", done.stderr)
            self.assertFalse(out.exists())
            with self.assertRaises(demo.NoCatalog):
                demo.build(out, catalog=tmp / name)
            self.assertFalse(out.exists())

    def test_the_build_cannot_open_the_households_data(self):
        """The guard the build installs refuses the repository's data folders (checked on names
        that do not exist, so nothing real is opened) and lets the one catalog through."""
        code = (f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); import demo, json\n"
                f"allowed = {str(ROOT / 'data' / 'no-such-catalog.json')!r}\n"
                "demo._guard_files(allowed)\n"
                "out = {}\n"
                f"for p in [allowed, {str(ROOT / 'data' / 'no-such-history.json')!r}, "
                f"{str(ROOT / 'web' / 'data' / 'no-such-recs.json')!r}, {str(ROOT / 'data' / 'no-such-folder')!r}]:\n"
                "    try:\n"
                "        open(p) if p.endswith('.json') else __import__('os').listdir(p)\n"
                "    except Exception as e:\n"
                "        out[p] = type(e).__name__\n"
                "print(json.dumps(out))")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(sorted(got.values()), ["FileNotFoundError", "PermissionError", "PermissionError", "PermissionError"])
        self.assertEqual(got[str(ROOT / "data" / "no-such-catalog.json")], "FileNotFoundError")


if __name__ == "__main__":
    unittest.main()
