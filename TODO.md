# TODO

* [~] feature: Prime recommendation engine - Nine hand-picked styles from the household watch history as sideways rows with watched titles greyed, and a scored heap by genre behind them, in a local web app (built and verified locally; nothing deployed)
* [ ] improve: Fill missing ratings - About a third of titles have no US rating in the JustWatch data and land in "Not rated"
* [ ] improve: Write notes for the newer picks - Only the first eight picks in each style carry a "why this" note
* [~] feature: Other streaming services - Netflix, Hulu, Disney+, HBO Max, Apple TV+, Paramount+ and Peacock catalogs downloaded, 290 hand-picked titles from them filed in the nine rows, service toggle in the app (built and verified locally; nothing deployed)
* [ ] bugfix: Alternate-title duplicates of watched titles - Some watched titles appear unwatched under their original-language or alternate titles on other services
* [~] feature: Services dropdown - The eight service buttons collapsed into one menu with checkboxes, "All services" and "Rent or buy too" (built and verified locally; nothing deployed)
* [~] feature: Pay-extra titles - Amazon and Apple store rent/buy catalogs downloaded (the most popular 700 per release-year bucket and type), tiles and sheets say included or the rent/buy price, hand-picked pay-extra titles filed in the rows (built locally; nothing deployed)
* [~] feature: Scheduled catalog refresh - refresh.py downloads every library, retires what left, rescues picks that fell out of a store sample, rebuilds and writes a change report; schedule.py installs the weekly launchd job (installed on this Mac for Monday 04:15; a Netflix-only run verified it, a full ten-library run has not happened yet)
* [~] feature: Watch history from every service - Import page with per-service export steps and an upload button; importers for Prime, Netflix, the Hulu and Disney+ PDF reports, and a generic reader for the rest (built locally; nothing deployed)
* [~] feature: Export guide per service - Each service has its own page with step-by-step export instructions, what is on file, an update log and its most-played titles; the Prime guide carries the console script the first export was made with (built locally; steps for the other seven are from help pages and live forms, not run signed in)
* [~] feature: Stats page - A wrapped-style look back over any period: hours, top 5, watching style, records, genres, calendar, rewatches; quick ranges and a from/to date picker, all time by default (built and checked locally)
* [~] feature: Watch History page - Every play newest first by month or week, a tile per title, endless scroll back in time, a toggle per service, year and quarter dividers, a scroll that snaps to each month, three tiles a month for hours, days with a play (a dot calendar) and hours a day; the upload page is now Import (built and checked locally)
* [~] improve: Stats, Watch History and Import links top right - The links sit at the top right of every page; the filters wrap in their own space (built and checked locally)
* [~] improve: Unknown watch date - "Not sure when" in the watched dialog saves the mark with no day (built and checked locally)
* [~] improve: New logo and tab icon - A poster-stack mark with the picked card, used as the tab icon too (built locally; nothing deployed)
* [~] feature: Add-on channels - Titles on a paid channel inside Prime Video or Apple TV (Paramount+, HBO Max, Starz and so on) in the catalog, marked on tiles and in the sheet, a menu switch, 56 hand-picked channel titles filed in the nine rows (42 of 128 channels downloaded; built and checked locally)
* [ ] improve: Remaining add-on channels - 86 small or niche channels wait for the weekly runs (300 requests a week); decide whether they are worth it or raise channels.MIN_TITLES
* [ ] improve: Channels already subscribed to - Let a household tick the channels it pays for so their titles count as included
* [ ] improve: Confirm the HBO Max, Apple TV+, Paramount+ and Peacock export formats - No one documents what their privacy-request files contain; the generic reader is untested against a real one
* [ ] improve: Try the Hulu and Disney+ report readers on a real PDF - Both layouts come from one public parser's notes; neither has been run on a real report here
* [~] improve: Released filter with several decades or a range - One menu with a checklist of decades and a from/to year pair, kept in the URL (built and checked locally)
* [~] feature: Demo household - scripts/demo.py builds an invented household through the real pipeline; serve.py --demo shows it; tests and README screenshots use it (built locally)
* [~] improve: Import page as a status list - One row per service with the watch history on file, the last import, the catalog and the last catalog check with titles added and removed; drop a file on a row to import it (built and checked locally)
* [~] feature: Unfinished series marker - A series left part-way shows where it stopped and how far it got on its newest Watch History tile, from episode counts per season kept by scripts/episodes.py; films cannot be marked because no export says how far one was played (built and checked locally)
* [ ] improve: Unfinished titles elsewhere - Show the same marker on the greyed watched tiles of the Picks rows and as a Stats panel
* [~] improve: Cost menu - Included, Add-on channels and Rent or buy are a menu of their own in the top bar, any of them on, instead of two switches inside the services menu (built and checked locally)
* [~] improve: Real-title demo and light screenshots - demo.py --real builds the invented household on real titles from the local catalog; README screenshots retaken from it in light mode

## 2026-12-15

* [x] small: Publish as a public repository - PII sweep, cross-model review, README and ignore file synthetic demo data and screenshots, so the code goes public and the history, picks and catalogs stay local (first review failed on four Stats counts and one TODO line, all fixed; second review to run)
