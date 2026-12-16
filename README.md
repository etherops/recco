# recco

A streaming recommender you run at home, with a coding agent as the recommender.

You give it your watch history. The agent (Claude Code, Codex or similar, working in this folder with
`AGENTS.md` as its brief) reads it, names the handful of styles you actually watch, and hand-picks
titles for each from what your services carry today. A small local web app shows the picks as rows of
posters, with your history, a look back at it, and the import pages.

Nothing here is a hosted service. Your history, the picks and the catalogs stay on your machine, in
`data/` and `web/data/`, which git ignores. Every title, name and number in this repository and its
tests is invented. The screenshots below show an invented household too, watching real films and
series (`python3 scripts/demo.py --real`); the posters belong to their owners.

![Picks: one row of posters per style](docs/picks.png)

## Try it with the demo household

It needs Python 3.8 or later and nothing else.

```bash
python3 scripts/demo.py
```

```bash
python3 serve.py --demo
```

Open http://127.0.0.1:8765. The first command builds an invented household into `demo/`: about 330
made-up titles with generated posters, about 1,500 plays on three services over five years, six
styles with picks. It runs offline, through the same importers and build steps as real data.

Once a catalog has been downloaded (`python3 scripts/fetch_catalog.py`), `python3 scripts/demo.py --real`
builds the same invented household on real films and series from it, with their posters. The viewing
is still made up.

## What is in the app

| Page | What it shows |
|---|---|
| Picks | One sideways row per style: the hand-picked titles, then what you already watched, greyed |
| Heap | The scored fallback list, one row per genre |
| Stats | A look back over any period: hours, top 5, watching style, records, genres, a calendar |
| Watch History | Every play, newest first, by month or week, filtered by service |
| Import | What is on file for each service, when its catalog was last checked, and the export steps |

A title is plain when a service you switched on includes it. One that needs an add-on channel inside
that service, or that the service rents or sells, says so on its tile.

| Stats | Watch History |
|---|---|
| ![Stats: hours, top 5 and watching style](docs/stats.png) | ![Watch History: a month at a time](docs/history.png) |

![Import: one row per service](docs/import.png)

## Use your own history

```bash
python3 serve.py
```

Open http://127.0.0.1:8765, go to **Import**, and follow the steps for a service to bring in its
export (drop the file on the service's row). Then:

```bash
python3 scripts/fetch_catalog.py amp nfx    # the services you have; see scripts/jw.py for the codes
python3 scripts/enrich_history.py
```

Now ask your agent to read `AGENTS.md` and write `data/styles.json` from your history, and build:

```bash
python3 scripts/recommend.py
```

`python3 scripts/schedule.py install` adds a weekly catalog refresh on macOS (launchd).

`pdftotext` (poppler) is needed only to read the PDF reports that Hulu and Disney+ send.

## Tests

```bash
python3 -m unittest discover tests
```

The tests use invented data and no network. `node` lets them also run the Stats counting
(`web/stats.js`), on fixtures and on the demo household; without it those tests are skipped.

## Good to know

- Catalogs come from JustWatch's public GraphQL endpoint. It is unofficial and has no key; the
  downloader is paced at one request a second and sends nothing about you. Use it gently and for
  yourself.
- Add-on channels (Paramount+, Starz, BritBox and so on inside Prime Video or the Apple TV app) are
  libraries of their own. The weekly refresh checks them in turns, at most 300 requests a run.
- Only the Prime Video export steps have been run end to end. Every method on the Import pages carries
  a label saying how far it was checked.
- Hours on the Stats page are listed running times of what was played, not minutes watched.
- A series is marked unfinished by comparing the episodes on file with the episodes in each season,
  which `scripts/episodes.py` keeps and the weekly refresh tops up. Films are not marked: no
  service's export says how far a film was played.
- `AGENTS.md` describes every script and the rules the recommender works by.

## Licence

MIT. See [LICENSE](LICENSE).
