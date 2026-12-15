"""The Stats page's counting (web/stats.js), run for real under node.

Every test hands small fixture titles to the actual stats.js and checks the answers, which were
worked out by hand from the fixtures. Nothing here re-implements stats.js.
"""
import json
import pathlib
import shutil
import subprocess
import unittest

STATS_JS = str(pathlib.Path(__file__).resolve().parent.parent / "web" / "stats.js")


def node(body, **data):
    """Run `body` (a JS function body that returns a value) with T = the real stats.js and each
    keyword argument bound as a const; return what it returned, through JSON."""
    script = "const T = require(%s);\n" % json.dumps(STATS_JS)
    script += "".join("const %s = %s;\n" % (k, json.dumps(v)) for k, v in data.items())
    script += "const out = (() => {\n%s\n})();\nconsole.log(JSON.stringify(out));\n" % body
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    if res.returncode:
        raise AssertionError("node failed:\n" + res.stderr)
    return json.loads(res.stdout)


def title(key, typ, plays, runtime=None, **kw):
    t = {"key": key, "title": key, "type": typ, "genres": [], "year": None, "released": None,
         "runtime": runtime, "rating": None, "imdb": None, "cast": [], "poster": "", "plays": plays}
    t.update(kw)
    return t


def eps(day, *names):
    return [[day, n] for n in names]


# The main fixture, read over January 2026 (31 days).
SHOW = title("Show", "tv", {"amp": [["2025-12-31", "S0 E1"]] + eps("2026-01-05", "S1 E1", "S1 E2", "S1 E3", "S1 E4")
                            + [["2026-01-06", "S1 E5"], ["2026-01-07", "S1 E6"], ["2026-01-10", "S1 E1"]]},
             runtime=40, genres=["drm"], rating="TV-14", imdb=8.5, cast=["Ann", "Bob"], year=2020, released="2019-01-01")
FILM = title("Film", "movie", {"amp": [["2026-01-05", ""]], "nfx": [["2026-01-20", ""]]},
             runtime=100, genres=["cmd"], rating="R", imdb=5.5, cast=["Ann", "Cy"], year=1990)
KID = title("Kid", "tv", {"amp": [["2026-01-20", "S1 E1"]]}, runtime=20, genres=["anm"], rating="TV-Y", imdb=5.0,
            cast=["Ann"], released="2026-01-18")
ONCE = title("Once", "tv", {"amp": [["2026-01-02", "S1 E1"]]}, runtime=30, genres=["drm"])
MAIN = [SHOW, FILM, KID, ONCE]

COMPUTE = """
const c = T.compute(T.prepare(titles), from, to);
return {
  unit: c.unit, totals: c.totals, ntime: c.time.length,
  time: c.time.filter((b) => b.tv || b.film).map((b) => [b.key, b.tv, b.film, b.top && b.top.title]),
  empty: c.time.filter((b) => !b.tv && !b.film).every((b) => b.top === null),
  genres: c.genres.map((g) => [g.g, g.mins, g.titles, g.share]),
  heat: c.heat.kind, heatYears: c.heat.years || null, heatCells: c.heat.cells || null,
  depth: c.depth.map((d) => [d.label, d.series]),
  audience: c.audience.map((a) => [a.name, a.mins]),
  again: c.again.map((a) => [a.title, a.n, a.mins, a.first, a.last, a.episodes, a.top, a.times]),
  faces: c.faces.map((f) => [f.name, f.titles, f.in]),
  records: c.records.map((r) => [r.id, r.big, r.title, r.line]),
  style: c.style.id,
};
"""


def compute(titles, frm, to):
    return node(COMPUTE, titles=titles, **{"from": frm, "to": to})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Range(unittest.TestCase):
    TODAY = "2026-12-15"

    def rng(self, key, first=None, last=None, frm=None, to=None):
        return node("return T.range(key, today, first, last, a, b);", key=key, today=self.TODAY,
                    first=first, last=last, a=frm, b=to)

    def test_presets_are_listed_in_page_order(self):
        self.assertEqual(node("return T.PRESETS.map((p) => p[0]);"), ["", "30d", "90d", "ytd", "1y", "last", "5y"])

    def test_every_preset(self):
        want = {
            "30d": ("2026-11-16", "2026-12-15", "the past 30 days"),
            "90d": ("2026-09-17", "2026-12-15", "the past 90 days"),
            "ytd": ("2026-01-01", "2026-12-15", "2026 so far"),
            "1y": ("2025-12-16", "2026-12-15", "the past year"),
            "last": ("2025-01-01", "2025-12-31", "2025"),
            "5y": ("2021-12-16", "2026-12-15", "the past 5 years"),
        }
        for key, (a, b, name) in want.items():
            with self.subTest(key=key):
                self.assertEqual(self.rng(key), {"key": key, "from": a, "to": b, "name": name})

    def test_a_past_year_is_whole_and_the_current_year_ends_today(self):
        self.assertEqual(self.rng("2024"), {"key": "2024", "from": "2024-01-01", "to": "2024-12-31", "name": "2024"})
        self.assertEqual(self.rng("2026"), {"key": "2026", "from": "2026-01-01", "to": "2026-12-15", "name": "2026"})

    def test_a_year_back_from_february_29(self):
        # 2028 is a leap year and 2027 is not: the year before Feb 29 starts the day after Feb 28.
        got = node('return ["1y", "5y"].map((k) => T.range(k, "2028-02-29", null, null).from);')
        self.assertEqual(got, ["2027-03-01", "2023-03-01"])

    def test_custom_puts_swapped_days_in_order(self):
        self.assertEqual(self.rng("custom", frm="2026-03-10", to="2026-02-01"),
                         {"key": "custom", "from": "2026-02-01", "to": "2026-03-10", "name": "Feb 1 to Mar 10, 2026"})
        self.assertEqual(self.rng("custom", frm="2025-12-30", to="2026-01-02")["name"], "Dec 30, 2025 to Jan 2, 2026")

    def test_all_time_is_first_to_last_on_file(self):
        self.assertEqual(self.rng("", first="2014-08-05", last="2026-12-01"),
                         {"key": "", "from": "2014-08-05", "to": "2026-12-01", "name": "all time"})
        self.assertEqual(self.rng("")["from"], self.TODAY)
        # A custom range with a bad day, or an unknown key, is all time.
        self.assertEqual(self.rng("custom", first="2014-08-05", last="2026-12-01", frm="2026-02-30", to="2026-03-01")["key"], "")
        self.assertEqual(self.rng("nonsense", first="2014-08-05", last="2026-12-01")["from"], "2014-08-05")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Prepare(unittest.TestCase):
    def test_lengths_repeats_and_span(self):
        titles = [
            title("A", "tv", {"amp": [["2020-01-01", "S1 E1"], ["2020-01-01", "S1 E1"], ["2020-01-03", "S1 E1"],
                                      ["2020-01-02", "S1 E2"]], "nfx": [["2020-01-05", ""]]}, runtime=30),
            title("B", "tv", {"amp": [["2020-06-06", "E1"]]}),
            title("C", "tv", {"amp": [["2018-03-03", "S1 E1"]]}, runtime=60),
            title("D", "tv", {"amp": [["2022-07-07", "S2 E3"]]}, runtime=50),
            title("M1", "movie", {"amp": [["2019-05-01", ""], ["2019-05-01", ""], ["2021-02-02", ""]]}, runtime=120),
            title("M2", "movie", {"amp": [["2020-02-02", ""]]}),
        ]
        got = node("""const P = T.prepare(titles);
            return {typical: P.typical, first: P.first, last: P.last, plays: P.plays,
                    titles: P.titles.map((t) => [t.title, t.mins, t.est, t.all.map((p) => [p.d, p.ep, p.code, p.again])])};""",
                   titles=titles)
        self.assertEqual(got["typical"], {"tv": 50, "movie": 120})
        self.assertEqual((got["first"], got["last"], got["plays"]), ("2018-03-03", "2022-07-07", 12))
        t = {x[0]: x[1:] for x in got["titles"]}
        self.assertEqual(t["A"], [30, False, [["2020-01-01", "S1 E1", "amp", False], ["2020-01-01", "S1 E1", "amp", False],
                                              ["2020-01-02", "S1 E2", "amp", False], ["2020-01-03", "S1 E1", "amp", True],
                                              ["2020-01-05", "", "nfx", False]]])
        self.assertEqual(t["B"][:2], [50, True])  # no runtime: the typical series length
        self.assertEqual(t["M2"][:2], [120, True])
        self.assertEqual([p[3] for p in t["M1"][2]], [False, False, True])  # same day is not again, a later day is

    def test_defaults_when_nothing_has_a_length(self):
        got = node("const P = T.prepare(titles); return [P.typical, P.titles.map((t) => t.mins)];",
                   titles=[title("x", "tv", {"amp": [["2020-01-01", "E1"]]}), title("y", "movie", {"amp": [["2020-01-01", ""]]})])
        self.assertEqual(got, [{"tv": 40, "movie": 100}, [40, 100]])

    def test_empty(self):
        self.assertEqual(node("const P = T.prepare([]); return [P.first, P.last, P.plays];"), [None, None, 0])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Buckets(unittest.TestCase):
    def test_unit_boundaries(self):
        cases = [("2026-01-01", "2026-02-14", "day"), ("2026-01-01", "2026-02-15", "week"),
                 ("2026-01-01", "2026-07-19", "week"), ("2026-01-01", "2026-07-20", "month"),
                 ("2025-01-01", "2026-12-31", "month"), ("2025-01-01", "2027-01-01", "year")]
        got = node("return cases.map(([a, b]) => T.unitFor(a, b));", cases=cases)
        self.assertEqual(got, [c[2] for c in cases])

    def bk(self, a, b, unit):
        return node("return T.buckets(a, b, u).map((x) => [x.key, x.name, x.label]);", a=a, b=b, u=unit)

    def test_days(self):
        self.assertEqual(self.bk("2026-01-30", "2026-02-02", "day"),
                         [["2026-01-30", "Jan 30, 2026", "Jan 30"], ["2026-01-31", "Jan 31, 2026", "31"],
                          ["2026-02-01", "Feb 1, 2026", "Feb 1"], ["2026-02-02", "Feb 2, 2026", "2"]])

    def test_weeks_start_on_monday(self):
        self.assertEqual([b[:2] for b in self.bk("2026-01-01", "2026-01-20", "week")],
                         [["2025-12-29", "Week of Dec 29, 2025"], ["2026-01-05", "Week of Jan 5, 2026"],
                          ["2026-01-12", "Week of Jan 12, 2026"], ["2026-01-19", "Week of Jan 19, 2026"]])

    def test_months_and_years(self):
        self.assertEqual(self.bk("2025-11-15", "2026-02-03", "month"),
                         [["2025-11", "Nov 2025", "Nov ’25"], ["2025-12", "Dec 2025", "Dec"],
                          ["2026-01", "Jan 2026", "Jan ’26"], ["2026-02", "Feb 2026", "Feb"]])
        self.assertEqual([b[0] for b in self.bk("2019-03-01", "2021-01-01", "year")], ["2019", "2020", "2021"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Compute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = compute(MAIN, "2026-01-01", "2026-01-31")

    def test_totals(self):
        t = self.c["totals"]
        self.assertEqual({k: t[k] for k in ("mins", "plays", "episodes", "filmPlays", "titles", "series", "films",
                                            "estimated", "activeDays", "span", "again")},
                         {"mins": 530, "plays": 11, "episodes": 9, "filmPlays": 2, "titles": 4, "series": 3, "films": 1,
                          "estimated": 0, "activeDays": 6, "span": 31, "again": 2})

    def test_plays_outside_the_range_are_left_out(self):
        t = compute(MAIN, "2025-12-31", "2025-12-31")["totals"]
        self.assertEqual((t["plays"], t["mins"], t["titles"]), (1, 40, 1))

    def test_time_buckets(self):
        self.assertEqual(self.c["unit"], "day")
        self.assertEqual(self.c["ntime"], 31)
        self.assertEqual(self.c["time"], [["2026-01-02", 30, 0, "Once"], ["2026-01-05", 160, 100, "Show"],
                                          ["2026-01-06", 40, 0, "Show"], ["2026-01-07", 40, 0, "Show"],
                                          ["2026-01-10", 40, 0, "Show"], ["2026-01-20", 20, 100, "Film"]])
        self.assertTrue(self.c["empty"])

    def test_genres(self):
        g = self.c["genres"]
        self.assertEqual([x[:3] for x in g], [["drm", 310, 2], ["cmd", 200, 1], ["anm", 20, 1]])
        self.assertAlmostEqual(g[0][3], 310 / 530)

    def test_depth_audience_again_faces(self):
        self.assertEqual(self.c["depth"], [["1", 2], ["2–5", 0], ["6–12", 1], ["13–25", 0], ["26–50", 0], ["51+", 0]])
        self.assertEqual(self.c["audience"], [["Little kids", 20], ["Family", 0], ["Teens", 280], ["Adults", 200], ["Not rated", 30]])
        self.assertEqual(self.c["again"], [["Film", 1, 100, "2026-01-20", "2026-01-20", 1, "", 2],
                                           ["Show", 1, 40, "2026-01-10", "2026-01-10", 1, "S1 E1", 0]])
        self.assertEqual(self.c["faces"], [["Ann", 3, ["Show", "Film", "Kid"]]])  # Bob and Cy are in one title each

    def test_a_face_in_two_titles_of_the_same_name_is_one_title(self):
        twins = [title("Twin", "tv", {"amp": [["2026-01-01", "E1"]]}, runtime=30, cast=["Zed"]),
                 title("Twin", "movie", {"amp": [["2026-01-02", ""]]}, runtime=90, cast=["Zed"])]
        self.assertEqual(compute(twins, "2026-01-01", "2026-01-31")["faces"], [])

    def test_heat_days_up_to_400_then_months(self):
        self.assertEqual(self.c["heat"], "days")
        self.assertEqual(compute(MAIN, "2025-01-01", "2026-02-04")["heat"], "days")
        wide = compute(MAIN, "2025-01-01", "2026-02-05")
        self.assertEqual((wide["heat"], wide["heatYears"], wide["heatCells"]),
                         ("months", ["2025", "2026"], {"2025-12": 40, "2026-01": 530}))

    def test_records(self):
        self.assertEqual(self.c["records"], [
            ["most", "4.7 hours", "Show", "7 episodes, Jan 2026"],
            ["binge", "4 episodes", "Show", "in one day, Jan 5, 2026"],
            ["week", "7 episodes", "Show", "in 6 days, Jan 5 to Jan 10, 2026"],
            ["day", "4.3 hours", "Show", "Jan 5, 2026: Show ×4 and 1 other"],
            ["streak", "3 days in a row", "Show", "Jan 5 to Jan 7, 2026, mostly Show"],
            ["break", "9 days off", "Film", "Jan 11 to Jan 19, 2026, back with Film"],
            ["again", "2 times", "Film", "in all, latest Jan 2026"],
            ["once", "1 series", "", "one episode each, never again. Latest: Once"],  # Kid is within 14 days of the last day
            ["best", "IMDb 8.5", "Show", "7 episodes"],
            ["guilty", "IMDb 5.5", "Film", "3.3 hours of it anyway"],
            ["early", "Day 3", "Kid", "released Jan 18, 2026"],
            ["face", "3 titles", "Ann", "Show, Film, Kid"],
        ])

    def test_first_on_record_shows_on_a_yearly_view(self):
        wide = compute(MAIN, "2024-01-01", "2026-01-31")
        self.assertIn(["first", "Dec 31, 2025", "Show", "where the history starts"], wide["records"])
        self.assertNotIn("first", [r[0] for r in self.c["records"]])

    def test_no_binge_under_three_and_no_week_when_it_is_one_day(self):
        one_day = [title("Bing", "tv", {"amp": eps("2026-01-05", "E1", "E2", "E3", "E4", "E5", "E6")}, runtime=40)]
        c = compute(one_day, "2026-01-05", "2026-01-05")
        self.assertEqual([r[0] for r in c["records"]], ["most", "binge"])
        two = [title("Pair", "tv", {"amp": eps("2026-01-05", "E1", "E2")}, runtime=40)]
        self.assertNotIn("binge", [r[0] for r in compute(two, "2026-01-01", "2026-01-31")["records"]])

    def test_guilty_needs_a_return_and_no_kids_rating(self):
        base = [title("High", "movie", {"amp": [["2026-03-01", ""]]}, runtime=130, imdb=9.0),
                title("Gee", "movie", {"amp": [["2026-03-02", ""], ["2026-03-05", ""]]}, runtime=100, imdb=5.0, rating="G"),
                title("Trash", "tv", {"amp": eps("2026-03-03", "E1", "E2", "E3")}, runtime=60, imdb=6.0, rating="TV-MA")]
        recs = {r[0]: r for r in compute(base, "2026-03-01", "2026-03-31")["records"]}
        self.assertEqual(recs["best"][1:3], ["IMDb 9.0", "High"])
        self.assertNotIn("guilty", recs)  # Gee is rated G; Trash has three episodes
        base[2]["plays"]["amp"].append(["2026-03-04", "E4"])
        recs = {r[0]: r for r in compute(base, "2026-03-01", "2026-03-31")["records"]}
        self.assertEqual(recs["guilty"], ["guilty", "IMDb 6.0", "Trash", "4 hours of it anyway"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Style(unittest.TestCase):
    def test_marathoner(self):
        t = [title("Bing", "tv", {"amp": eps("2026-01-05", "E1", "E2", "E3", "E4", "E5", "E6")}, runtime=40)]
        self.assertEqual(compute(t, "2026-01-05", "2026-01-05")["style"], "marathon")

    def test_film_buff(self):
        t = [title("F1", "movie", {"amp": [["2026-01-03", ""]]}, runtime=100),
             title("F2", "movie", {"amp": [["2026-01-20", ""]]}, runtime=100)]
        self.assertEqual(compute(t, "2026-01-01", "2026-01-30")["style"], "films")

    def test_sampler(self):
        t = [title("S%d" % m, "tv", {"amp": [["2026-%02d-01" % m, "E1"]]}, runtime=30) for m in range(1, 7)]
        t.append(title("Late", "tv", {"amp": [["2026-12-01", "E1"]]}, runtime=30))
        self.assertEqual(compute(t, "2026-01-01", "2026-12-31")["style"], "sampler")

    def test_rewatcher(self):
        self.assertEqual(compute(MAIN, "2026-01-01", "2026-01-31")["style"], "again")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class OnThisDay(unittest.TestCase):
    def test_earlier_years_newest_first(self):
        titles = [title("A", "tv", {"amp": [["2024-03-01", "E1"], ["2024-03-01", "E2"], ["2025-03-01", "E3"],
                                            ["2026-03-01", "E4"]]}, runtime=30),
                  title("M", "movie", {"amp": [["2024-03-01", ""], ["2023-03-02", ""]]}, runtime=100)]
        got = node("return T.onThisDay(T.prepare(titles), today).map((y) => [y.year, y.items.map((i) => [i.title, i.n])]);",
                   titles=titles, today="2026-03-01")
        self.assertEqual(got, [["2025", [["A", 1]]], ["2024", [["M", 1], ["A", 2]]]])

    def test_only_the_chosen_period_when_one_is_given(self):
        titles = [title("A", "tv", {"amp": [["2023-03-01", "E1"], ["2024-03-01", "E2"], ["2025-03-01", "E3"]]}, runtime=30)]
        got = node("return T.onThisDay(T.prepare(titles), today, from, to).map((y) => y.year);",
                   titles=titles, today="2026-03-01", **{"from": "2024-01-01", "to": "2024-12-31"})
        self.assertEqual(got, ["2024"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Formatters(unittest.TestCase):
    def test_hours(self):
        mins = [59, 60, 90, 594, 600, 60000]
        self.assertEqual(node("return mins.map(T.hours);", mins=mins),
                         ["1 hour", "1 hour", "1.5 hours", "9.9 hours", "10 hours", "1,000 hours"])

    def test_how_long(self):
        days = [1, 59, 60, 729, 730, 1000]
        self.assertEqual(node("return days.map(T.howLong);", days=days),
                         ["1 day", "59 days", "2 months", "24 months", "2 years", "2.7 years"])

    def test_days_and_counts(self):
        got = node("""return [T.count(1, "series", "series"), T.count(1234, "play"), T.fmtDay("2026-01-05"),
            T.fmtMonth("2026-01-05"), T.fmtSpan("2026-01-05", "2026-01-05"), T.fmtSpan("2025-12-30", "2026-01-02"),
            T.isDay("2026-02-28"), T.isDay("2026-02-30"), T.isDay("2026-2-3"), T.isDay(null),
            T.addDays("2024-02-28", 1), T.addDays("2026-01-01", -1), T.between("2026-01-01", "2026-03-01")];""")
        self.assertEqual(got, ["1 series", "1,234 plays", "Jan 5, 2026", "Jan 2026", "Jan 5, 2026",
                               "Dec 30, 2025 to Jan 2, 2026", True, False, False, False, "2024-02-29", "2025-12-31", 59])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WheelStep(unittest.TestCase):
    """One notch of a wheel mouse on the Watch History page, which snaps to the start of each month."""

    STOPS = [0, 606, 1050, 1402, 1837]

    def steps(self, moves, height):
        return node("return moves.map(([from, down]) => T.wheelStep(stops, from, 100, down, height));",
                    stops=self.STOPS, moves=moves, height=height)

    def test_a_notch_moves_one_month_when_months_fit_the_window(self):
        got = self.steps([[0, True], [606, True], [1050, True], [1402, False], [1050, False], [606, False]], 900)
        self.assertEqual(got, [606, 1050, 1402, 1050, 606, 0])

    def test_nothing_to_step_to_at_either_end(self):
        self.assertEqual(self.steps([[0, False], [1837, True]], 900), [None, None])

    def test_a_notch_from_between_two_stops_goes_to_the_one_ahead(self):
        self.assertEqual(self.steps([[700, True], [700, False]], 900), [1050, 606])

    def test_a_month_taller_than_the_window_scrolls_freely_then_steps(self):
        # The first month runs from 0 to 606 in a window 420 high: the page can rest up to 186.
        got = self.steps([[0, True], [60, True], [100, True], [186, True], [606, True]], 420)
        self.assertEqual(got, [None, None, 186, 606, 1050])
        # Going up: from the next month to this one's start, and freely while there is room inside.
        self.assertEqual(self.steps([[606, False], [150, False], [80, False]], 420), [0, None, 0])

    def test_a_step_always_moves_so_the_page_cannot_stick(self):
        got = node("""
            const bad = [];
            for (const height of [300, 420, 700, 900, 1400]) for (let from = 0; from <= 1837; from += 7) for (const down of [true, false]) {
              const to = T.wheelStep(stops, from, 100, down, height);
              if (to !== null && (down ? to <= from : to >= from)) bad.push([height, from, down, to]);
            }
            return bad;""", stops=self.STOPS)
        self.assertEqual(got, [])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Progress(unittest.TestCase):
    """How far a series got, and where it was left."""

    def of(self, plays, today="2026-06-01", **kw):
        got = node("const p = T.progress(T.prepare([t]).titles[0], today); return p && [p.done, p.label, p.text, p.season, p.ep, p.of, p.more, p.fresh, Math.round(p.share * 100)];",
                   t=title("Run", "tv", {"amp": plays}, **kw), today=today)
        return got

    def test_a_series_stopped_inside_a_season(self):
        plays = eps("2026-01-05", "S1 E1", "S1 E2", "S1 E3") + eps("2026-01-09", "S2 E1 The Guide", "S2 E4")
        got = self.of(plays, eps={"1": 3, "2": 10}, seasons=2)
        # The part watched goes by the highest episode reached in each season: 3 + 4 of 13.
        self.assertEqual(got, [False, "S2 E4/10", "Left at season 2, episode 4 of 10", 2, 4, 10, 0, False, 54])

    def test_later_seasons_never_started(self):
        got = self.of(eps("2026-01-05", "S1 E1", "S1 E2"), eps={"1": 2, "2": 6, "3": 6}, seasons=3)
        self.assertEqual(got[:3] + got[6:7], [False, "S1 of 3", "Stopped after season 1 of 3", 2])
        # Stopped inside a season with more behind it: both are said.
        got = self.of(eps("2026-01-05", "S1 E1"), eps={"1": 2, "2": 6}, seasons=2)
        self.assertEqual(got[1:3], ["S1 E1/2", "Left at season 1, episode 1 of 2; 1 more season after it"])

    def test_a_series_seen_to_its_last_episode_is_finished(self):
        got = self.of(eps("2026-01-05", "S1 E1", "S1 E2") + eps("2026-01-06", "S2 E6"), eps={"1": 2, "2": 6}, seasons=2)
        self.assertEqual(got[:3] + got[8:], [True, "S2 of 2", "Finished", 100])

    def test_a_recent_play_reads_as_still_watching(self):
        got = self.of(eps("2026-05-20", "S1 E1", "S1 E2"), eps={"1": 8}, seasons=1)
        self.assertEqual((got[2], got[7]), ("Watching season 1, episode 2 of 8", True))
        got = self.of(eps("2026-05-20", "S1 E1", "S1 E2"), eps={"1": 2, "2": 5, "3": 5, "4": 5}, seasons=4)
        self.assertEqual(got[2], "Up to season 1 of 4")

    def test_season_counts_alone_still_say_what_was_not_started(self):
        got = self.of(eps("2026-01-05", "S2 E1"), seasons=5)
        self.assertEqual(got[:3] + got[5:7] + got[8:], [False, "S2 of 5", "Stopped after season 2 of 5", None, 3, 40])

    def test_nothing_is_claimed_without_something_to_judge_by(self):
        self.assertIsNone(self.of(eps("2026-01-05", "S1 E1")))                                # no counts at all
        self.assertIsNone(self.of(eps("2026-01-05", "S1 E3"), seasons=1))                     # the season's length is unknown
        self.assertIsNone(self.of(eps("2026-01-05", "The Pilot"), eps={"1": 8}, seasons=1))   # neither a season nor a number
        self.assertIsNone(self.of(eps("2026-01-05", "S0 E1"), eps={"1": 8}, seasons=1))       # only a special
        got = node("return T.progress(T.prepare([t]).titles[0], '2026-06-01');", t=title("Film", "movie", {"amp": [["2026-01-05", ""]]}))
        self.assertIsNone(got)                                                                # a film: no export says how far

    def test_an_episode_number_past_the_count_counts_as_the_end(self):
        got = self.of(eps("2026-01-05", "S1 E12"), eps={"1": 10}, seasons=1)
        self.assertEqual(got[:2], [True, "S1 of 1"])

    def test_episodes_named_but_not_numbered_are_counted(self):
        # Some services' exports give a season and an episode name, with no episode number.
        plays = eps("2026-01-05", "S1 The Start", "S1 The Middle") + eps("2026-01-06", "S1 The Start")
        got = self.of(plays, eps={"1": 6}, seasons=1)
        self.assertEqual(got[:3], [False, "S1 2/6", "Left in season 1: 2 of 6 episodes"])
        got = self.of(eps("2026-01-05", "S1 One", "S1 Two"), eps={"1": 2, "2": 4}, seasons=2)
        self.assertEqual(got[:3], [False, "S1 of 2", "Stopped after season 1 of 2"])
        got = self.of(eps("2026-01-05", "S1 One", "S1 Two"), eps={"1": 2}, seasons=1)
        self.assertEqual(got[:2], [True, "S1 of 1"])

    def test_season_numbers_with_gaps_are_counted_not_subtracted(self):
        got = self.of(eps("2026-01-05", "S3 E2"), eps={"1": 2, "3": 2, "7": 2, "9": 2}, seasons=4)
        self.assertEqual(got[:3] + got[6:7] + got[8:], [False, "S3 of 9", "Stopped after season 3 of 9", 2, 25])   # 2 of 8 episodes

    def test_counts_that_stop_short_of_the_catalogs_seasons_do_not_read_as_finished(self):
        # Three seasons exist but only the first has a count on file.
        # The bar is one season of three, not all the episodes that happen to have a count.
        got = self.of(eps("2026-01-05", "S1 E1", "S1 E2"), eps={"1": 2}, seasons=3)
        self.assertEqual(got[:3] + got[6:7] + got[8:], [False, "S1 of 3", "Stopped after season 1 of 3", 2, 33])
        # Played into a season that has no count: one season is still left after it, and the season
        # of unknown length counts as half seen (half a season of three).
        got = self.of(eps("2026-01-05", "S2 E1"), eps={"1": 2}, seasons=3)
        self.assertEqual(got[:3] + got[6:7] + got[8:], [False, "S2 of 3", "Stopped after season 2 of 3", 1, 17])

    def test_an_episode_with_no_season_is_season_one(self):
        got = self.of(eps("2026-01-05", "E2 Second"), eps={"1": 6}, seasons=1)
        self.assertEqual(got[1], "S1 E2/6")

    def test_history_marks_only_the_newest_entry_of_an_unfinished_series(self):
        run = title("Run", "tv", {"amp": eps("2026-01-05", "S1 E1") + eps("2026-02-03", "S1 E2")}, eps={"1": 8}, seasons=1)
        done = title("Done", "tv", {"amp": eps("2026-01-05", "S1 E1", "S1 E2")}, eps={"1": 2}, seasons=1)
        got = node("""return T.history(T.prepare(titles), "month", null, "2026-06-01")
            .map((g) => [g.key, g.items.map((it) => [it.title, it.left ? it.left.label : null])]);""", titles=[run, done, FILM])
        self.assertEqual(got, [["2026-02", [["Run", "S1 E2/8"]]],
                               ["2026-01", [["Film", None], ["Done", None], ["Run", None]]]])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class History(unittest.TestCase):
    """The Watch History page's list: plays newest first, a month or a week at a time."""

    def test_the_daily_average_is_over_every_day_and_only_the_days_so_far_in_the_running_period(self):
        out = node("""
            const P = T.prepare(titles), of = (unit, today) => T.history(P, unit, null, today).map((g) => [g.key, g.mins, g.days, g.span]);
            return [of("month", "2026-01-25"), of("month", "2026-03-02"), of("month", "2026-01-08"), of("week", "2026-01-21")];
        """, titles=[SHOW, FILM, KID])
        # January is still running on the 25th: 500 minutes over 25 days, not over its 5 watch days.
        self.assertEqual(out[0], [["2026-01", 500, 5, 25], ["2025-12", 40, 1, 31]])
        # Once the month is over, all 31 days count.
        self.assertEqual(out[1][0], ["2026-01", 500, 5, 31])
        # A "today" earlier than the latest play never drops the days that have plays.
        self.assertEqual(out[2][0], ["2026-01", 500, 5, 20])
        # The week of Monday the 19th has run three days by Wednesday the 21st; earlier weeks count seven.
        self.assertEqual([g[3] for g in out[3]][:2], [3, 7])

    def test_months_newest_first_with_one_entry_a_title(self):
        out = node("""
            const g = T.history(T.prepare(titles), "month");
            return g.map((m) => [m.key, m.name, m.mins, m.plays, m.titles, m.days,
                m.items.map((it) => [it.title, it.n, it.mins, it.first, it.last, it.codes, it.plays.map((p) => p.d + " " + p.ep)]),
                m.cal, m.span]);
        """, titles=[SHOW, FILM, KID])
        # Every day of the month is in `cal`, with the minutes played on it.
        jan = out[0][7]
        self.assertEqual((len(jan), jan[0]["d"], jan[-1]["d"]), (31, "2026-01-01", "2026-01-31"))
        self.assertEqual([c["d"][8:] for c in jan if c["mins"]], ["05", "06", "07", "10", "20"])
        self.assertEqual(sum(c["mins"] for c in jan), 500)
        # With no "today", a group covers every day of its month: 500 minutes over 31 days.
        self.assertEqual([m[8] for m in out], [31, 31])
        # January has plays on the 5th, 6th, 7th, 10th and 20th: five days.
        self.assertEqual([m[:6] for m in out], [["2026-01", "January 2026", 500, 10, 3, 5], ["2025-12", "December 2025", 40, 1, 1, 1]])
        self.assertEqual(out[0][6], [
            ["Film", 2, 200, "2026-01-05", "2026-01-20", ["amp", "nfx"], ["2026-01-20 ", "2026-01-05 "]],
            ["Kid", 1, 20, "2026-01-20", "2026-01-20", ["amp"], ["2026-01-20 S1 E1"]],
            ["Show", 7, 280, "2026-01-05", "2026-01-10", ["amp"],
             ["2026-01-10 S1 E1", "2026-01-07 S1 E6", "2026-01-06 S1 E5", "2026-01-05 S1 E4", "2026-01-05 S1 E3",
              "2026-01-05 S1 E2", "2026-01-05 S1 E1"]]])
        self.assertEqual(out[1][6], [["Show", 1, 40, "2025-12-31", "2025-12-31", ["amp"], ["2025-12-31 S0 E1"]]])

    def test_weeks_start_on_monday(self):
        out = node("""
            return T.history(T.prepare(titles), "week").map((w) => [w.key, w.name, w.plays, w.items.map((it) => it.title)]);
        """, titles=[SHOW, FILM, KID])
        self.assertEqual(out, [
            ["2026-01-19", "Jan 19 to Jan 25, 2026", 2, ["Film", "Kid"]],
            ["2026-01-05", "Jan 5 to Jan 11, 2026", 8, ["Show", "Film"]],
            ["2025-12-29", "Dec 29, 2025 to Jan 4, 2026", 1, ["Show"]]])

    def test_one_service_only(self):
        out = node("""
            const P = T.prepare(titles);
            return [T.history(P, "month", ["nfx"]).map((m) => [m.key, m.plays, m.mins, m.items.map((it) => [it.title, it.n, it.codes])]),
                    T.history(P, "month", []).reduce((a, m) => a + m.plays, 0), T.history(P, "month", ["zzz"])];
        """, titles=[SHOW, FILM, KID])
        self.assertEqual(out, [[["2026-01", 1, 100, [["Film", 1, ["nfx"]]]]], 11, []])


if __name__ == "__main__":
    unittest.main()
