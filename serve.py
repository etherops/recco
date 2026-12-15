"""Serve the recco web app on localhost and save the feedback buttons.

    python3 serve.py            # http://127.0.0.1:8765
    python3 serve.py --demo     # the synthetic household in demo/ (build it: python3 scripts/demo.py)

The household's data is in data/ and web/data/, or under RECCO_HOME when that is set
(scripts/paths.py); --demo is RECCO_HOME=demo. /data/<file> is served from the web-data
folder in force.

Feedback ("liked", "seen", "nope") is written to data/feedback.json and is
folded into the next run of scripts/recommend.py. A mark is stored as the bare
verdict, or as {"verdict": ..., "date": "YYYY-MM-DD"} when the app sent the day
it was watched.

The Import page uploads a watch-history export for one service
(POST /api/history?provider=nfx&name=file.csv, the file as the body). The file
is parsed and kept by scripts/imports.py, then the history is looked up and the
picks rebuilt in the background; GET /api/history reports the providers, what
each has on file, and how that job is going.
"""
import datetime
import functools
import http.server
import json
import os
import pathlib
import posixpath
import sys
import threading
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent
DEMO = ROOT / "demo"
if __name__ == "__main__" and "--demo" in sys.argv[1:]:
    os.environ["RECCO_HOME"] = str(DEMO)  # before the scripts read where the data lives
sys.path.insert(0, str(ROOT / "scripts"))
import fetch_catalog  # noqa: E402
import imports  # noqa: E402
import jw  # noqa: E402
import paths  # noqa: E402

MAX_UPLOAD = 64 * 1024 * 1024
FEEDBACK = paths.DATA / "feedback.json"
WEB_DATA = paths.WEB_DATA
VERDICTS = {"liked", "seen", "nope"}


def read_feedback():
    return json.loads(FEEDBACK.read_text()) if FEEDBACK.exists() else {}


def apply_mark(fb, tid, verdict, date=None):
    """Set or clear one title's mark in fb. Raises ValueError on a bad verdict or date."""
    if verdict is None:
        fb.pop(tid, None)
        return fb
    if verdict not in VERDICTS:
        raise ValueError("bad verdict")
    if date is None:
        fb[tid] = verdict
        return fb
    if not isinstance(date, str) or len(date) != 10:
        raise ValueError("bad date")
    datetime.date.fromisoformat(date)  # ValueError unless it is a real YYYY-MM-DD day
    fb[tid] = {"verdict": verdict, "date": date}
    return fb


class Rebuild:
    """The one background job that folds uploaded history into the app's data."""

    def __init__(self, work=None):
        self.work = work or imports.rebuild
        self.lock = threading.Lock()
        self.state = {"state": "idle", "message": "", "result": None}
        self.again = False
        self.thread = None

    def start(self):
        """Run the rebuild; if one is already running, run once more when it ends."""
        with self.lock:
            if self.state["state"] == "running":
                self.again = True
                return
            self.state = {"state": "running", "message": "Starting", "result": None}
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def _say(self, *words):
        self.state["message"] = " ".join(str(w) for w in words)

    def _run(self):
        while True:
            try:
                result = self.work(log=self._say)
                done = {"state": "done", "message": "", "result": result}
            except Exception as e:  # shown on the page; the server keeps running
                done = {"state": "error", "message": str(e) or type(e).__name__, "result": None}
            with self.lock:
                if not self.again:
                    self.state = done
                    return
                self.again = False


REBUILD = Rebuild()


def channels_run(parent, runs):
    """One entry summing the last downloads of the add-on channels sold inside `parent`, or None
    when none of them was downloaded yet."""
    mine = [runs[c] for c, info in jw.CHANNELS.items() if info["parent"] == parent and c in runs]
    if not mine:
        return None

    def total(key):
        got = [r[key] for r in mine if r.get(key) is not None]
        return sum(got) if got else None
    distinct = runs.get(fetch_catalog.channels_key(parent)) or {}
    return {"code": fetch_catalog.channels_key(parent), "channels": True, "store": False,
            "at": max(r["at"] for r in mine), "titles": distinct.get("titles", total("titles")),
            "added": total("added"), "retired": total("retired"), "count": len(mine)}


def catalog_runs():
    """{service code: [the last catalog download of the service, then of its rent-or-buy store,
    then one entry summing its add-on channels]}."""
    runs = fetch_catalog.runs()
    stores = {service: store for store, service in jw.STORES.items()}
    out = {}
    for code in jw.SERVICES:
        mine = [dict(runs[c], code=c, store=c != code) for c in (code, stores.get(code)) if c in runs]
        channels = channels_run(code, runs)
        if channels:
            mine.append(channels)
        if mine:
            out[code] = mine
    return out


def history_status():
    have, catalog = imports.status(), catalog_runs()
    return {"providers": [dict(info, code=code, catalog=catalog.get(code, []), **have.get(code, {}))
                          for code, info in imports.PROVIDERS.items()],
            "job": REBUILD.state}


def upload(provider, name, data):
    """Keep one uploaded export and start the rebuild. Raises ValueError if it cannot be read."""
    if provider not in imports.PROVIDERS:
        raise ValueError("unknown provider")
    if not data:
        raise ValueError("the file is empty")
    summary = imports.add(provider, data, pathlib.PurePath(name or "").name)
    REBUILD.start()
    return summary


class Handler(http.server.SimpleHTTPRequestHandler):
    def _json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/feedback":
            return self._json(read_feedback())
        if self.path.split("?")[0] == "/api/history":
            return self._json(history_status())
        return super().do_GET()

    def post_history(self, query):
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_UPLOAD:
            return self._json({"error": "the file is too large"}, 413)
        q = urllib.parse.parse_qs(query)
        try:
            summary = upload(q.get("provider", [""])[0], q.get("name", [""])[0], self.rfile.read(size))
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        return self._json(dict(history_status(), added=summary))

    def do_POST(self):
        path, _, query = self.path.partition("?")
        if path == "/api/history":
            return self.post_history(query)
        if path != "/api/feedback":
            return self._json({"error": "not found"}, 404)
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            tid, verdict, date = str(req["id"]), req.get("verdict"), req.get("date")
        except (ValueError, KeyError, TypeError):
            return self._json({"error": "bad request"}, 400)
        try:
            fb = apply_mark(read_feedback(), tid, verdict, date)
        except (ValueError, TypeError) as e:
            return self._json({"error": str(e)}, 400)
        FEEDBACK.write_text(json.dumps(fb, indent=1, sort_keys=True))
        return self._json(fb)

    def translate_path(self, path):
        """/data/<file> comes from the web-data folder in force; everything else from web/."""
        route = posixpath.normpath(urllib.parse.unquote(urllib.parse.urlsplit(path).path))
        if route == "/data" or route.startswith("/data/"):
            page = self.directory
            self.directory = str(WEB_DATA)
            try:
                return super().translate_path(route[len("/data"):] or "/")
            finally:
                self.directory = page
        return super().translate_path(path)

    def end_headers(self):
        # Data is never kept by the browser; the page and its scripts are checked on every load,
        # so an edit shows at once.
        path = self.path.split("?")[0]
        self.send_header("Cache-Control", "no-store" if path.endswith(".json") or path.startswith("/api/") else "no-cache")
        super().end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    if "--demo" in sys.argv[1:]:
        if not (DEMO / "web-data" / "recs.json").exists():
            sys.exit(f"No demo built in {DEMO}. Build it first: python3 scripts/demo.py")
        print(f"demo household: RECCO_HOME={DEMO}", flush=True)
    elif paths.HOME:
        print(f"RECCO_HOME={paths.HOME}", flush=True)
    handler = functools.partial(Handler, directory=str(ROOT / "web"))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as srv:
        print(f"recco on http://127.0.0.1:{port}", flush=True)
        srv.serve_forever()
