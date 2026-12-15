"""Read watch-history exports from every service and keep them under data/history.

Used by serve.py (the Import page uploads a file per service):

    imports.parse("nfx", data, "NetflixViewingHistory.csv")  # -> [(date, kind, title, episode)]
    imports.add("nfx", data, "NetflixViewingHistory.csv")    # parse, keep, report what is new
    imports.status()                                         # what each service has on file
    imports.rebuild()                                        # identify titles, rebuild the picks

A file is recognised by its shape, never by its name: the headerless Prime
export, a table (CSV, TSV, JSON, an HTML table) whose title and date columns are
found by header, the Hulu and Disney+ privacy-report PDFs (via poppler's
pdftotext), and, last, a plain list of titles. A ZIP is opened and its best
member read. Every row comes out in the Prime export's shape:
(YYYY-MM-DD, "Series" | "Movie", title, episode).

Plays per service are kept in data/history/<code>.csv, newest first; each
upload is kept untouched in data/history/raw/.
"""
import collections
import csv
import datetime
import html.parser
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import enrich_history  # noqa: E402
import guides  # noqa: E402
import history  # noqa: E402
import jw  # noqa: E402
import paths  # noqa: E402
import recommend  # noqa: E402

# What the Import page shows for each service: its name and its export guide (guides.py).
PROVIDERS = collections.OrderedDict((code, dict(name=jw.SERVICES[code], **guides.GUIDES[code])) for code in jw.SERVICES)

# Exact header names (lower case) known per service, tried before the generic guess.
# Add a service's columns here once a real export has been seen.
COLUMNS = {
    "amp": {"date": ["date watched", "playback start datetime (utc)", "playback hour"],
            "title": ["title"], "episode": ["episode", "episode title"], "kind": ["type", "video type"]},
    "nfx": {"date": ["date", "start time"], "title": ["title"]},
}
# Member names inside a ZIP that are preferred when they parse (the shape still decides).
PREFERRED = ("viewinghistory", "viewingactivity", "video play activity", "playback activity")

# Generic header guesses: a header contains one of these words...
TITLE_WORDS = ("title", "name", "program", "content", "video", "movie", "show", "series", "episode")
DATE_WORDS = ("watched", "viewed", "played", "playback", "start", "date", "timestamp", "time", "when")
# ...and none of these tokens.
NOT_TITLE = {"profile", "device", "user", "account", "country", "language", "genre", "type", "id", "identifier",
             "path", "url", "image", "file", "provider", "channel", "network", "duration", "rating", "number",
             "num", "no", "count", "season", "kind", "category", "service", "quality", "code", "length"}
NOT_DATE = {"release", "released", "air", "aired", "birth", "added", "add", "created", "modified", "updated",
            "expire", "expires", "expiration", "end", "duration", "runtime", "length", "purchase", "zone", "ended",
            "seconds", "minutes"}
MOVIE_KINDS = {"movie", "movies", "film"}
SERIES_KINDS = {"series", "episode", "show", "tv", "tv show", "tv series", "season"}
# Kinds that say nothing about film or show (Prime's "Feature" covers episodes too): the title decides.
OTHER_KINDS = {"feature", "full", "promo", "trailer", "bonus", "clip", "extra"}
JUNK_KINDS = ("trailer", "promo", "teaser", "hook", "preview", "bonus", "clip")
BLANKS = {"", "not available", "n/a", "na", "none", "null", "-"}

_NUM = history._NUM
_COLON_MARK = re.compile(
    rf"^(?:(?P<word>season|part|volume|series|book|chapter|collection)\s+(?P<n>\d+|{_NUM})"
    rf"|limited series|mini-?series|(?P<ep>(?:episode|ep\.?)\s*\d+.*))$", re.I)
_PRIME_EP = re.compile(r"^(?P<rest>.+?)\s+-\s+(?:season|staffel|saison|temporada|stagione|series)\s+(?P<n>\d+)$", re.I)
_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


# ---------------------------------------------------------------- small helpers

def today():
    return paths.today().isoformat()


def clean(value):
    """A cell without stray quote characters; '' for the ways exports write 'nothing'."""
    v = str(value if value is not None else "").strip().strip('"').strip()
    return "" if v.lower() in BLANKS else v


def _date(y, m, d):
    try:
        return datetime.date(y, m, d).isoformat()
    except ValueError:
        return None


def _year(y):
    y = int(y)
    return y + (2000 if y < 70 else 1900) if y < 100 else y


def to_date(value, dayfirst=False):
    """'YYYY-MM-DD' from the date forms exports use, or None."""
    v = clean(value)
    if not v:
        return None
    if re.fullmatch(r"\d{9,13}(\.\d+)?", v):  # epoch seconds or milliseconds
        n = float(v)
        n = n / 1000 if n > 1e11 else n
        return datetime.datetime.utcfromtimestamp(n).date().isoformat()
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:$|[T\s])", v)
    if m:
        return _date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"(\d{1,2})([/.\-])(\d{1,2})\2(\d{2}|\d{4})(?:$|[T\s,])", v)
    if m:
        a, b, y = int(m.group(1)), int(m.group(3)), _year(m.group(4))
        if m.group(2) == "." or a > 12 or (dayfirst and b <= 12):
            a, b = b, a
        return _date(y, a, b)
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})", v)  # 03 Sep 2026, 30 May, 2026
    if m and m.group(2)[:3].lower() in _MONTHS:
        return _date(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    m = re.match(r"(?:[A-Za-z]+,?\s+)?([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", v)  # Dec 14, 2026
    if m and m.group(1)[:3].lower() in _MONTHS:
        return _date(int(m.group(3)), _MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
    return None


def dayfirst(values):
    """True when a column of n/n/n dates is written day first (some first part is over 12)."""
    first = second = 0
    for v in values:
        m = re.match(r"\s*(\d{1,2})[/-](\d{1,2})[/-]\d{2,4}", v or "")
        if m:
            first = max(first, int(m.group(1)))
            second = max(second, int(m.group(2)))
    return first > 12 and second <= 12


def decode(data):
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    if len(data) >= 4 and b"\x00" in data[:4]:
        return data.decode("utf-16-be" if data[0] == 0 else "utf-16-le", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def _tokens(header):
    h = re.sub(r"([a-z])([A-Z])", r"\1 \2", header)
    return set(re.findall(r"[a-z]+", h.lower()))


def _words(header):
    return " ".join(sorted(_tokens(header))) + " " + header.lower()


# ---------------------------------------------------------------- titles

def catalog_names():
    """(movie names, show names) from the local catalog, normalised; empty without one."""
    path = enrich_history.CATALOG
    try:
        stamp = (str(path), path.stat().st_mtime)
    except OSError:
        return set(), set()
    if _CAT[0] != stamp:
        movies, shows = set(), set()
        for t in enrich_history.load_catalog():
            (movies if t.get("type") == "movie" else shows).add(history.norm(t.get("title")))
        _CAT[:] = [stamp, (movies, shows)]
    return _CAT[1]


_CAT = [None, (set(), set())]


def _colon_parts(title):
    return [p.strip() for p in re.split(r":\s+", title) if p.strip()]


def _hyphen_shows(rest):
    """'Pilot-Moth-Girl' -> ['Moth-Girl', 'Girl']: each possible show after an unspaced hyphen."""
    return [rest[m.end():].strip() for m in re.finditer(r"(?<=\S)-(?=\S)", rest)]


class Titles:
    """Splits combined titles ('Show: Season 1: Episode', 'Episode-Show - Season 2') for one file."""

    def __init__(self, titles):
        self.movies, self.shows = catalog_names()
        self.prefix = collections.Counter()
        self.hyphen = collections.Counter()
        for t in set(titles):
            parts = _colon_parts(t)
            if len(parts) > 1:
                self.prefix[history.norm(parts[0])] += 1
            m = _PRIME_EP.match(t)
            if m:
                for show in _hyphen_shows(m.group("rest")):
                    self.hyphen[history.norm(show)] += 1

    def split(self, title):
        """(kind, title, episode) for one combined title."""
        m = _PRIME_EP.match(title)
        if m:
            show, episode = self._prime(m.group("rest"))
            return "Series", f"{show} Season {m.group('n')}", episode
        parts = _colon_parts(title)
        for i in range(1, len(parts)):
            mark = _COLON_MARK.match(parts[i])
            if mark and (mark.group("ep") or i < len(parts) - 1):
                show = ": ".join(parts[:i])
                if mark.group("ep"):
                    return "Series", show, ": ".join(parts[i:])
                name = f"{show} Season {mark.group('n')}" if mark.group("n") else show
                return "Series", name, ": ".join(parts[i + 1:])
        whole = history.norm(title)
        if whole in self.movies:
            return "Movie", title, ""
        if len(parts) > 1:
            head = history.norm(parts[0])
            if self.prefix[head] >= 3 or head in self.shows:
                return "Series", parts[0], ": ".join(parts[1:])
        if whole in self.shows:
            return "Series", title, ""
        return "Movie", title, ""

    def _prime(self, rest):
        shows = _hyphen_shows(rest)
        if not shows:
            return rest, ""
        known = [s for s in shows if history.norm(s) in self.shows]
        if known:
            show = max(known, key=len)
        else:
            top = max(self.hyphen[history.norm(s)] for s in shows)
            show = max((s for s in shows if self.hyphen[history.norm(s)] == top), key=len)
        return show, rest[: len(rest) - len(show)].rstrip("-").strip()


# ---------------------------------------------------------------- tables

def _pick(headers, words, banned, taken=(), exact=()):
    """Index of the first header in `exact`, else the first containing one of `words` in priority order."""
    low = [h.strip().lower() for h in headers]
    for name in exact:
        if name in low and low.index(name) not in taken:
            return low.index(name)
    for w in words:
        for i, h in enumerate(headers):
            if i not in taken and w in h.lower() and not (_tokens(h) & banned):
                return i
    return None


def _mostly(values, test, share=0.5):
    vals = [v for v in values if clean(v)]
    return bool(vals) and sum(1 for v in vals if test(v)) >= share * len(vals)


def _columns(code, headers, body):
    """Map roles to column indexes, or None when no title and date column can be found."""
    known = COLUMNS.get(code, {})
    col = lambda i: [r[i] if i < len(r) else "" for r in body[:200]]  # noqa: E731
    is_num = lambda v: clean(v).isdigit()  # noqa: E731
    cols = {}
    low = [h.lower() for h in headers]
    for i, h in enumerate(low):
        if "supplemental" in h:
            cols["skip"] = i
    for i, h in enumerate(low):
        if _tokens(headers[i]) & {"type", "kind", "category"} and i != cols.get("skip"):
            cols.setdefault("types", []).append(i)
            vals = {clean(v).lower() for v in col(i)} - {""}
            if "kind" not in cols and vals and vals <= MOVIE_KINDS | SERIES_KINDS | OTHER_KINDS:
                cols["kind"] = i
    for i, h in enumerate(low):
        toks = _tokens(headers[i])
        if "season" in toks and not toks & {"title", "name"} and _mostly(col(i), is_num):
            cols["season"] = i
        if "episode" in toks and not toks & {"type", "id"} and _mostly(col(i), is_num, 0.9):
            cols["epnum"] = i
    taken = {v for k, v in cols.items() if k != "types"}
    named = [i for name in known.get("date", ()) for i, h in enumerate(low) if h.strip() == name]
    named += [i for w in DATE_WORDS for i, h in enumerate(headers) if w in h.lower() and not _tokens(h) & NOT_DATE]
    date = next((i for i in named if i not in taken and _mostly(col(i), to_date)), None)
    if date is None:  # headers in another language: any column of dates
        date = next((i for i in range(len(headers)) if i not in taken and _mostly(col(i), to_date, 0.8)), None)
    if date is None:
        return None
    cols["date"] = date
    taken.add(date)
    series = _pick(headers, ("series", "show"), NOT_TITLE | {"episode"}, taken)
    episode = _pick(headers, ("episode",), NOT_TITLE - {"number", "no", "num"}, taken | {series},
                    known.get("episode", ()))
    if episode is not None and _mostly(col(episode), is_num, 0.9):
        episode = None
    title = _pick(headers, ("title",), NOT_TITLE | {"episode", "series", "show"}, taken | {series, episode},
                  known.get("title", ()))
    if title is None:
        title = _pick(headers, TITLE_WORDS, NOT_TITLE | {"episode", "series", "show"}, taken | {series, episode})
    if title is None:
        title, series = (series, None) if series is not None else (episode, None)
        if title == episode:
            episode = None
    if title is None:
        return None
    cols.update(title=title, series=series, episode=episode)
    return {k: v for k, v in cols.items() if v is not None and k != "types"}, cols.get("types", [])


def from_table(code, rows):
    """Rows from a table with a header within its first ten lines; None when no header fits."""
    rows = [r for r in rows if any(clean(c) for c in r)]
    for start in range(min(10, len(rows))):
        headers = [clean(h) or h.strip() for h in rows[start]]
        if len(headers) < 2:
            continue
        got = _columns(code, headers, rows[start + 1:])
        if got:
            return _table_rows(got[0], got[1], rows[start + 1:])
    return None


def _table_rows(cols, types, body):
    get = lambda r, k: clean(r[cols[k]]) if k in cols and cols[k] < len(r) else ""  # noqa: E731
    first = dayfirst([get(r, "date") for r in body])
    titles = Titles([get(r, "title") for r in body])
    out = []
    for r in body:
        date, title, episode = to_date(get(r, "date"), first), get(r, "title"), get(r, "episode")
        if not title:  # a film in a file whose title column is the show's: its name is in the episode column
            title, episode = episode, ""
        if not date or not title or get(r, "skip"):
            continue
        kind = get(r, "kind").lower()
        if any(w in clean(r[i]).lower() for i in types if i < len(r) for w in JUNK_KINDS):
            continue
        series, season, epnum = get(r, "series"), get(r, "season"), get(r, "epnum")
        if series:
            name = f"{series} Season {season}" if season.isdigit() and season != "0" else series
            ep = episode or (title if title != series else "") or (f"Episode {epnum}" if epnum else "")
            out.append((date, "Series", name, ep))
        elif kind in MOVIE_KINDS:
            out.append((date, "Movie", title, ""))
        elif kind in SERIES_KINDS or season or epnum or episode:
            if not (episode or season or epnum):
                got = titles.split(title)
                if got[0] == "Series":
                    out.append((date,) + got)
                    continue
            name = f"{title} Season {season}" if season.isdigit() and season != "0" else title
            out.append((date, "Series", name, episode or (f"Episode {epnum}" if epnum else "")))
        else:
            out.append((date,) + titles.split(title))
    return out


def _delimited(text):
    """csv rows with the delimiter that splits the first lines most consistently."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:30]
    best, score = ",", -1
    for d in ("\t", ",", ";", "|"):
        widths = [len(r) for r in csv.reader(lines, delimiter=d)]
        if not widths or max(widths) < 2:
            continue
        common = collections.Counter(widths).most_common(1)[0]
        s = common[1] * 10 + common[0] * (d == "\t")
        if s > score:
            best, score = d, s
    return list(csv.reader(io.StringIO(text), delimiter=best))


def _prime_rows(rows):
    """The headerless Prime export: date, Series|Movie, title, episode."""
    rows = [r for r in rows if any(c.strip() for c in r)]
    good = [r for r in rows if len(r) >= 4 and r[1].strip() in ("Series", "Movie") and to_date(r[0])]
    if not rows or len(good) < 0.8 * len(rows):
        return None
    # Cells are kept as they are, so a re-upload matches the plays already on file.
    return [(to_date(r[0]), r[1].strip(), r[2], r[3]) for r in good if r[2].strip()]


def _flatten(obj, prefix=""):
    out = {}
    for k, v in obj.items():
        name = f"{prefix} {k}".strip()
        if isinstance(v, dict):
            out.update(_flatten(v, name))
        elif not isinstance(v, list):
            out[name] = "" if v is None else str(v)
    return out


def _json_records(obj):
    """The longest list of objects anywhere in a JSON document."""
    best = []
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            best = obj
        for x in obj:
            got = _json_records(x)
            best = got if len(got) > len(best) else best
    elif isinstance(obj, dict):
        for v in obj.values():
            got = _json_records(v)
            best = got if len(got) > len(best) else best
    return best


class _HTMLTables(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


# ---------------------------------------------------------------- PDF reports

HULU = ("episode name", "series name", "season", "last played at")
DISNEY = ("date", "service", "profile", "program", "season")


def pdf_text(data):
    """The PDF's text laid out as on the page, from poppler's pdftotext."""
    exe = shutil.which("pdftotext") or next(
        (p for p in ("/opt/homebrew/bin/pdftotext", "/usr/local/bin/pdftotext") if os.path.exists(p)), None)
    if not exe:
        raise ValueError("Reading a PDF needs poppler (brew install poppler); "
                         "or paste the table into a text file and upload that.")
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "report.pdf"
        path.write_bytes(data)
        done = subprocess.run([exe, "-layout", str(path), "-"], capture_output=True, timeout=120)
    if done.returncode:
        raise ValueError("That PDF could not be read.")
    return done.stdout.decode("utf-8", "replace")


def _chunks(line):
    """[(start, text)] for the parts of a line separated by two or more spaces."""
    return [(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", line)]


def _header_at(line, names):
    got = [t.lower() for _, t in _chunks(line)]
    return all(n in got for n in names) and len(got) == len(names)


def _cells(line, starts):
    """Each chunk of a line under the column whose header starts nearest to it."""
    cells = [""] * len(starts)
    for pos, text in _chunks(line):
        i = min(range(len(starts)), key=lambda j: abs(starts[j] - pos))
        cells[i] = (cells[i] + " " + text).strip()
    return cells


def _merge(lines, starts):
    cells = [""] * len(starts)
    for ln in lines:
        for i, c in enumerate(_cells(ln, starts)):
            cells[i] = (cells[i] + " " + c).strip()
    return cells


def _report_rows(text, names, top_aligned):
    """Table rows from a pdftotext page layout: [cells] per row, or None without the header.

    Hulu prints a row's wrapped lines under the line with the date (top_aligned) and
    separates rows by blank lines; Disney prints them above it, with no blank lines.
    """
    lines = text.replace("\f", "\n").splitlines()
    head = next((i for i, ln in enumerate(lines) if _header_at(ln, names)), None)
    if head is None:
        return None
    date_col = names.index("date") if "date" in names else len(names) - 1
    starts = [pos for pos, _ in _chunks(lines[head])]
    rows, block = [], []

    def flush():
        if block:
            rows.append(_merge(block, starts))
        block.clear()

    for ln in lines[head + 1:]:
        if not ln.strip():
            if top_aligned:
                flush()
            continue
        if _header_at(ln, names):  # repeated on a new page, maybe shifted
            flush()
            starts = [pos for pos, _ in _chunks(ln)]
            continue
        parts = _chunks(ln)
        dated = to_date(_cells(ln, starts)[date_col])
        if len(parts) == 1 and parts[0][0] < 2 and not dated and not (top_aligned and block):
            if re.search(r"\d", parts[0][1]):
                continue  # a page number
            break  # the next section's heading
        if top_aligned:
            if dated:
                flush()
            block.append(ln)
        else:
            block.append(ln)
            if dated:
                flush()
    if top_aligned:
        flush()
    return rows


def _hulu(text):
    rows = _report_rows(text, HULU, top_aligned=True)
    if rows is None:
        return None
    dated = [to_date(r[3]) for r in rows if to_date(r[3])]
    undated = min(dated) if dated else today()  # older rows lack a date; they are at least this old
    out = []
    for episode, series, season, played in ([clean(c) for c in r] for r in rows):
        date = to_date(played) or undated
        if not episode:
            continue
        if not series:
            out.append((date, "Movie", episode, ""))
        else:
            name = f"{series} Season {season}" if season.isdigit() and season != "0" else series
            out.append((date, "Series", name, episode))
    return out


def _disney(text):
    rows = _report_rows(text, DISNEY, top_aligned=False)
    if rows is None:
        return None
    out = []
    for date, _service, _profile, program, season in ([clean(c) for c in r] for r in rows):
        date = to_date(date)
        if not date or not (program or season):
            continue
        if season:
            out.append((date, "Series", season, program))
        else:
            out.append((date, "Movie", program, ""))
    return out


def _pdf(data):
    text = pdf_text(data)
    for read in (_hulu, _disney):
        got = read(text)
        if got:
            return got
    raise ValueError("No watch-history table found in that PDF (looked for Hulu's Watch History "
                     "and Disney's Titles Watched). Paste the table into a text file and upload that.")


# ---------------------------------------------------------------- parse

def _zip(code, data):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("That ZIP file is damaged.")
    found = []
    for info in zf.infolist():
        name = info.filename
        if info.is_dir() or "__MACOSX" in name or pathlib.PurePath(name).name.startswith("."):
            continue
        if not re.search(r"\.(csv|tsv|txt|json|html?|zip|pdf)$", name, re.I):
            continue
        try:
            rows = _parse(code, zf.read(name), plain=False)
        except ValueError:
            continue
        if rows:
            low = re.sub(r"[^a-z]", "", name.lower())
            found.append((any(re.sub(r"[^a-z]", "", p) in low for p in PREFERRED), len(rows), rows))
    if not found:
        raise ValueError("No watch history found in that ZIP.")
    return max(found, key=lambda f: (f[0], f[1]))[2]


_DATED = re.compile(r"(\d{4}-\d{2}-\d{2})\s*[\t,;]\s*(.+)$")


def _readable(line):
    """Could this line be a title? Printable, not absurdly long, with a letter or digit in it."""
    return len(line) <= 200 and line.isprintable() and "\ufffd" not in line and any(c.isalnum() for c in line)


def _plain(text):
    """One title per line, optionally 'YYYY-MM-DD<tab or comma>title'; undated lines get today."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    items = []
    for ln in lines:
        m = _DATED.match(ln)
        items.append((m.group(1), m.group(2).strip()) if m else (today(), ln))
    if not all(_readable(t) for _, t in items):
        raise ValueError("That file is not a watch history: not a table with titles and dates, and not a list of titles.")
    titles = Titles([t for _, t in items])
    return [(d,) + titles.split(t) for d, t in items]


def _parse(code, data, plain=True):
    if data[:4] == b"PK\x03\x04":
        return _zip(code, data)
    if data[:5] == b"%PDF-":
        return _pdf(data)
    text = decode(data).replace("\x00", "")
    head = text.lstrip()[:200].lower()
    if head.startswith(("{", "[")):
        try:
            recs = [_flatten(r) for r in _json_records(json.loads(text))]
        except ValueError:
            recs = None
        if recs is not None:
            headers = list(dict.fromkeys(k for r in recs for k in r))
            got = from_table(code, [headers] + [[r.get(h, "") for h in headers] for r in recs]) if recs else None
            if got is None:
                raise ValueError("No title and date fields found in that JSON"
                                 + (f" (saw: {', '.join(headers[:12])})." if recs else "."))
            return got
    if head.startswith(("<!doctype html", "<html")) or "<table" in text[:5000].lower():
        p = _HTMLTables()
        p.feed(text)
        got = from_table(code, p.rows) if p.rows else None
        if got is None:
            raise ValueError("That web page has no table of titles and dates in it.")
        return got
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if plain and lines and all(_DATED.match(ln.strip()) for ln in lines):
        return _plain(text)
    rows = _delimited(text)
    got = _prime_rows(rows)
    if got is None:
        got = from_table(code, rows)
    if got is not None:
        return got
    tabular = [r for r in rows if len(r) >= 2]
    if not plain or (len(tabular) >= 2 and len(tabular) >= 0.8 * len([r for r in rows if r])):
        seen = ", ".join(c.strip() for c in (tabular or rows or [[]])[0][:12])
        raise ValueError(f"Could not find a title and a date column (saw: {seen})." if seen
                         else "That file has no watch history in it.")
    return _plain(text)


def parse(code, data, filename=""):
    """[(date, "Series" | "Movie", title, episode)] from one export. Raises ValueError if unreadable.

    The filename is not used to decide the format; it is kept for the record."""
    if not data or not data.strip():
        raise ValueError("The file is empty.")
    rows = _parse(code, data)
    if not rows:
        raise ValueError("No plays found in that file.")
    return rows


# ---------------------------------------------------------------- storage

def _path(code):
    return history.HISTORY_DIR / f"{code}.csv"


def _raw_dir():
    return history.HISTORY_DIR / "raw"


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        for r in sorted(rows, key=lambda r: (r[0], r[1:]), reverse=True):
            w.writerow(r)
    os.replace(tmp, path)


def _log_path():
    return history.HISTORY_DIR / "log.json"


def _log():
    """Every upload so far, oldest first: [{"code", "at", "file", "rows", "new_rows", "titles"}]."""
    try:
        return json.loads(_log_path().read_text())
    except (OSError, ValueError):
        return []


def _summary(rows):
    keys = {f[0] for f in (history.fold(k, t) for _, k, t, _ in rows) if f}
    dates = [r[0] for r in rows]
    return {"rows": len(rows), "titles": len(keys), "first": min(dates) if dates else None,
            "last": max(dates) if dates else None}


def add(code, data, filename=""):
    """Parse one upload, keep it, and merge its plays into data/history/<code>.csv."""
    if code not in PROVIDERS:
        raise ValueError("unknown provider")
    rows = set(parse(code, data, filename))
    on_file = history.read_rows(_path(code))
    known = on_file | (history.read_rows(history.EXPORT) if code == "amp" else set())
    new = rows - known
    stamp = paths.now().strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", pathlib.PurePath(filename or "").name).strip("._")[:80] or "upload"
    raw = _raw_dir() / f"{code}-{stamp}-{safe}"
    n = 1
    while raw.exists():
        n += 1
        raw = _raw_dir() / f"{code}-{stamp}-{n}-{safe}"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(data)
    if new:
        _write(_path(code), on_file | new)
    summary = dict(_summary(rows), new_rows=len(new))
    entry = {"code": code, "at": paths.now().isoformat(timespec="seconds"), "file": safe,
             "rows": summary["rows"], "new_rows": summary["new_rows"], "titles": summary["titles"]}
    _log_path().write_text(json.dumps(_log() + [entry], indent=1))
    return summary


def updates(code):
    """When this service's history was brought up to date, newest first:
    [{"date", "file", "rows", "new_rows"}]. Prime's first export predates the upload page,
    so it is listed by its file's date."""
    out = [(e["at"], {"date": e["at"][:10], "file": e["file"], "rows": e["rows"], "new_rows": e["new_rows"]})
           for e in _log() if e.get("code") == code]
    if code == "amp" and history.EXPORT.exists():
        n = len(history.read_rows(history.EXPORT))
        at = datetime.datetime.fromtimestamp(history.EXPORT.stat().st_mtime).isoformat(timespec="seconds")
        out.append((at, {"date": at[:10], "file": history.EXPORT.name, "rows": n, "new_rows": n}))
    return [u for _, u in sorted(out, key=lambda x: x[0])][::-1]


def insights(rows, top=5):
    """What one service's plays say: the most-played titles, the latest thing watched, plays a year."""
    plays, names, years, latest = collections.Counter(), {}, collections.Counter(), None
    for date, kind, title, _ in sorted(rows):
        f = history.fold(kind, title)
        if not f:
            continue
        key, typ, name, _ = f
        plays[key] += 1
        names[key] = (name, typ)
        years[date[:4]] += 1
        latest = {"title": name, "type": typ, "date": date}
    return {"top": [{"title": names[k][0], "type": names[k][1], "plays": n} for k, n in plays.most_common(top)],
            "latest": latest, "years": dict(sorted(years.items()))}


def status():
    """{code: rows, titles, first, last, uploaded, updates, top, latest, years} for each service
    with history on file. `uploaded` is the day of the latest update."""
    out = {}
    for code, rows in history.rows_by_source().items():
        if code in PROVIDERS and rows:
            ups = updates(code)
            out[code] = dict(_summary(rows), uploaded=ups[0]["date"] if ups else None, updates=ups, **insights(rows))
    return out


def rebuild(log=print):
    """Identify every watched title, write data/history.json, then rebuild the picks."""
    log("Identifying titles")
    result = enrich_history.run(log)
    log("Rebuilding picks")
    try:
        recommend.main()
    except SystemExit as e:  # recommend exits when the catalog is missing
        raise RuntimeError(str(e.code or "The picks could not be rebuilt."))
    return result
