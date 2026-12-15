/* The counting behind the Stats page. Pure functions over web/data/stats.json: no page, no network,
   so tests/test_stats_page.py runs this same file under node.

   A play is one row of a watch history: a film, or one episode. Time is running time (the listed
   length of the film or of an episode), not minutes actually sat through; a title with no listed
   length counts as a typical one of its kind. Days are the days in the history files, which for the
   Prime export are UTC days. */
(function (root) {
"use strict";

const DAY = 864e5;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ms = (d) => Date.parse(d + "T00:00:00Z");
const isoOf = (t) => new Date(t).toISOString().slice(0, 10);
const addDays = (d, n) => isoOf(ms(d) + n * DAY);
const between = (a, b) => Math.round((ms(b) - ms(a)) / DAY);          // whole days from a to b
const weekday = (d) => (new Date(ms(d)).getUTCDay() + 6) % 7;          // Monday is 0
const monday = (d) => addDays(d, -weekday(d));
const isDay = (d) => /^\d{4}-\d{2}-\d{2}$/.test(d || "") && !isNaN(ms(d)) && isoOf(ms(d)) === d;
/* The day after the same date n years back; Feb 29 counts from Feb 28 where that year has no 29th. */
function yearsBack(d, n) {
  const t = new Date(ms(d)), month = t.getUTCMonth();
  t.setUTCFullYear(t.getUTCFullYear() - n);
  if (t.getUTCMonth() !== month) t.setUTCDate(0);
  return addDays(isoOf(t), 1);
}

const count = (n, word, many) => n.toLocaleString("en-US") + " " + (n === 1 ? word : many || word + "s");
const fmtDay = (d) => `${MONTHS[+d.slice(5, 7) - 1]} ${+d.slice(8, 10)}, ${d.slice(0, 4)}`;
const fmtMonth = (d) => `${MONTHS[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`;
const fmtSpan = (a, b) => a === b ? fmtDay(a)
  : a.slice(0, 4) === b.slice(0, 4) ? `${MONTHS[+a.slice(5, 7) - 1]} ${+a.slice(8, 10)} to ${fmtDay(b)}` : `${fmtDay(a)} to ${fmtDay(b)}`;
const fmtMonths = (a, b) => fmtMonth(a) === fmtMonth(b) ? fmtMonth(a) : `${fmtMonth(a)} to ${fmtMonth(b)}`;
function hours(mins) {
  const h = mins / 60;
  if (h < 10) { const v = Math.round(h * 10) / 10; return v + (v === 1 ? " hour" : " hours"); }
  return Math.round(h).toLocaleString("en-US") + " hours";
}
function howLong(days) {
  if (days < 60) return count(days, "day");
  if (days < 730) return count(Math.round(days / 30.44), "month");
  return (Math.round(days / 365.25 * 10) / 10) + " years";
}

/* The quick ranges, in the order the page offers them. A four-digit year is a range too. */
const PRESETS = [["", "All time"], ["30d", "Past 30 days"], ["90d", "Past 90 days"], ["ytd", "Year to date"],
  ["1y", "Past year"], ["last", "Last year"], ["5y", "Past 5 years"]];

/* { from, to, name } for a range key. `today` is the reader's day; `first` and `last` are the first and
   last day on file, which is what "all time" means. `from` and `to` are used when the key is "custom". */
function range(key, today, first, last, from, to) {
  const y = +today.slice(0, 4);
  if (key === "custom" && isDay(from) && isDay(to)) {
    const [a, b] = from <= to ? [from, to] : [to, from];
    return { key, from: a, to: b, name: fmtSpan(a, b) };
  }
  if (/^\d{4}$/.test(key)) {
    const end = key + "-12-31";
    return { key, from: key + "-01-01", to: +key === y && today < end ? today : end, name: key };
  }
  switch (key) {
    case "30d": return { key, from: addDays(today, -29), to: today, name: "the past 30 days" };
    case "90d": return { key, from: addDays(today, -89), to: today, name: "the past 90 days" };
    case "ytd": return { key, from: y + "-01-01", to: today, name: y + " so far" };
    case "1y": return { key, from: yearsBack(today, 1), to: today, name: "the past year" };
    case "last": return { key, from: (y - 1) + "-01-01", to: (y - 1) + "-12-31", name: String(y - 1) };
    case "5y": return { key, from: yearsBack(today, 5), to: today, name: "the past 5 years" };
  }
  return { key: "", from: first || today, to: last || today, name: "all time" };
}

/* Read stats.json once: give every title a length, put its plays in one list oldest first, and mark
   the plays that are a second (or later) sitting of the same film or episode on a later day. */
function prepare(titles) {
  const middle = (xs) => { xs = xs.slice().sort((a, b) => a - b); return xs.length ? xs[Math.floor((xs.length - 1) / 2)] : 0; };
  const typical = {
    tv: middle(titles.filter((t) => t.type === "tv" && t.runtime).map((t) => t.runtime)) || 40,
    movie: middle(titles.filter((t) => t.type !== "tv" && t.runtime).map((t) => t.runtime)) || 100,
  };
  const list = titles.map((t) => {
    const all = [];
    for (const [code, plays] of Object.entries(t.plays || {})) for (const [d, ep] of plays) all.push({ d, ep: ep || "", code, again: false });
    all.sort((a, b) => (a.d < b.d ? -1 : a.d > b.d ? 1 : 0));
    const seen = new Map();
    for (const p of all) {
      if (t.type === "tv" && !p.ep) continue;                       // an episode with no name cannot be matched
      if (seen.has(p.ep) && seen.get(p.ep) < p.d) p.again = true;
      if (!seen.has(p.ep)) seen.set(p.ep, p.d);
    }
    return Object.assign({}, t, { mins: t.runtime || typical[t.type === "tv" ? "tv" : "movie"], est: !t.runtime, all });
  });
  const days = list.flatMap((t) => t.all.map((p) => p.d)).sort();
  return { titles: list, typical, first: days[0] || null, last: days[days.length - 1] || null, plays: days.length };
}

/* One column a day up to 45 days, a week up to 200 days, a month up to two years, a year beyond. */
function unitFor(from, to) {
  const span = between(from, to) + 1;
  const months = (+to.slice(0, 4) - +from.slice(0, 4)) * 12 + (+to.slice(5, 7) - +from.slice(5, 7)) + 1;
  return span <= 45 ? "day" : span <= 200 ? "week" : months <= 24 ? "month" : "year";
}
const KEY = { day: (d) => d, week: monday, month: (d) => d.slice(0, 7), year: (d) => d.slice(0, 4) };
function buckets(from, to, unit) {
  const out = [];
  if (unit === "day") {
    for (let d = from; d <= to; d = addDays(d, 1)) {
      out.push({ key: d, name: fmtDay(d), label: !out.length || d.slice(8) === "01" ? `${MONTHS[+d.slice(5, 7) - 1]} ${+d.slice(8)}` : String(+d.slice(8)) });
    }
    if (out.length > 16) out.forEach((b, i) => { if (i && b.key.slice(8) !== "01" && weekday(b.key)) b.label = ""; });
  } else if (unit === "week") {
    for (let d = monday(from); d <= to; d = addDays(d, 7)) out.push({ key: d, name: "Week of " + fmtDay(d), label: `${MONTHS[+d.slice(5, 7) - 1]} ${+d.slice(8)}` });
    if (out.length > 14) out.forEach((b, i) => { if (i % 2) b.label = ""; });
  } else if (unit === "month") {
    const n = (+to.slice(0, 4) - +from.slice(0, 4)) * 12 + (+to.slice(5, 7) - +from.slice(5, 7)) + 1;
    for (let y = +from.slice(0, 4), m = +from.slice(5, 7), i = 0; i < n; i++, m === 12 ? (m = 1, y++) : m++) {
      const yy = "’" + String(y).slice(2);
      const label = n > 24 ? (m === 1 ? String(y) : "") : n > 13 ? ((m - 1) % 3 ? "" : MONTHS[m - 1] + (m === 1 || !i ? " " + yy : ""))
        : MONTHS[m - 1] + (m === 1 || !i ? " " + yy : "");
      out.push({ key: `${y}-${String(m).padStart(2, "0")}`, name: `${MONTHS[m - 1]} ${y}`, label });
    }
  } else {
    const a = +from.slice(0, 4), b = +to.slice(0, 4);
    for (let y = a; y <= b; y++) out.push({ key: String(y), name: String(y), label: b - a >= 12 ? "’" + String(y).slice(2) : String(y) });
  }
  return out;
}

const KIDS = ["TV-Y", "TV-Y7", "TV-Y7-FV", "G", "TV-G"];
const AUDIENCES = [["Little kids", KIDS], ["Family", ["PG", "TV-PG"]], ["Teens", ["PG-13", "TV-14"]], ["Adults", ["R", "TV-MA", "NC-17"]]];
const DEPTHS = [[1, 1, "1"], [2, 5, "2–5"], [6, 12, "6–12"], [13, 25, "13–25"], [26, 50, "26–50"], [51, Infinity, "51+"]];

const best = (items, score) => {
  let top = null, high = -Infinity;
  for (const it of items) { const s = score(it); if (s > high) { high = s; top = it; } }
  return top;
};
/* The row that took the most time over a set of days. */
function mostOn(perDay, dayList) {
  const mins = new Map();
  for (const d of dayList) for (const [r, n] of perDay[d].by) mins.set(r, (mins.get(r) || 0) + n * r.t.mins);
  const top = best(mins, ([, m]) => m);
  return top ? top[0] : null;
}

/* Everything the page shows for the plays from `from` to `to`, both days included. */
function compute(P, from, to) {
  const rows = [];
  for (const t of P.titles) {
    const plays = t.all.filter((p) => p.d >= from && p.d <= to);
    if (!plays.length) continue;
    rows.push({ t, plays, n: plays.length, mins: plays.length * t.mins, first: plays[0].d, last: plays[plays.length - 1].d,
      again: plays.filter((p) => p.again).length });
  }
  rows.sort((a, b) => b.mins - a.mins || b.n - a.n || a.t.title.localeCompare(b.t.title));
  const sum = (xs, f) => xs.reduce((a, x) => a + f(x), 0);
  const tv = rows.filter((r) => r.t.type === "tv"), films = rows.filter((r) => r.t.type !== "tv");
  const mins = sum(rows, (r) => r.mins), plays = sum(rows, (r) => r.n);

  const perDay = {};
  for (const r of rows) for (const p of r.plays) {
    const d = perDay[p.d] || (perDay[p.d] = { mins: 0, plays: 0, by: new Map() });
    d.mins += r.t.mins; d.plays++; d.by.set(r, (d.by.get(r) || 0) + 1);
  }
  const days = Object.keys(perDay).sort();
  const span = between(from, to) + 1;
  const totals = {
    mins, plays, episodes: sum(tv, (r) => r.n), filmPlays: sum(films, (r) => r.n),
    titles: rows.length, series: tv.length, films: films.length,
    estimated: rows.filter((r) => r.t.est).length, activeDays: days.length, span,
    perWeek: mins / (span / 7), perActiveDay: days.length ? mins / days.length : 0,
    again: sum(rows, (r) => r.again),
  };

  /* time: one bucket per column, with who led it and the genre it leaned to */
  const genreMins = {}, genrePlays = {}, genreTitles = {};
  for (const r of rows) for (const g of r.t.genres || []) {
    genreMins[g] = (genreMins[g] || 0) + r.mins; genrePlays[g] = (genrePlays[g] || 0) + r.n; genreTitles[g] = (genreTitles[g] || 0) + 1;
  }
  const unit = unitFor(from, to), keyOf = KEY[unit], index = {};
  const time = buckets(from, to, unit).map((b) => (index[b.key] = Object.assign(b, { tv: 0, film: 0, plays: 0, by: new Map(), g: {} })));
  for (const r of rows) for (const p of r.plays) {
    const b = index[keyOf(p.d)];
    if (!b) continue;
    b[r.t.type === "tv" ? "tv" : "film"] += r.t.mins; b.plays++; b.by.set(r, (b.by.get(r) || 0) + 1);
    for (const g of r.t.genres || []) b.g[g] = (b.g[g] || 0) + r.t.mins;
  }
  for (const b of time) {
    const all = b.tv + b.film;
    const top = best(b.by, ([r, n]) => n * r.t.mins);
    b.top = top ? { title: top[0].t.title, poster: top[0].t.poster || "", type: top[0].t.type, n: top[1], mins: top[1] * top[0].t.mins } : null;
    // The genre this bucket leaned to: the one furthest above its usual share, among those that were a fifth of the bucket.
    const lean = all >= 300 ? best(Object.entries(b.g).filter(([, m]) => m / all >= 0.2), ([g, m]) => (m / all) / (genreMins[g] / mins)) : null;
    b.genre = lean ? { g: lean[0], share: lean[1] / all, lift: (lean[1] / all) / (genreMins[lean[0]] / mins) } : null;
    delete b.by; delete b.g;
  }

  const genres = Object.keys(genreMins).map((g) => ({ g, mins: genreMins[g], plays: genrePlays[g], titles: genreTitles[g], share: mins ? genreMins[g] / mins : 0 }))
    .sort((a, b) => b.mins - a.mins);

  const weekdays = WEEKDAYS.map((name) => ({ name, mins: 0, plays: 0 }));
  for (const d of days) { weekdays[weekday(d)].mins += perDay[d].mins; weekdays[weekday(d)].plays += perDay[d].plays; }

  /* heat: every day of up to about a year as a calendar; beyond that, every month of every year */
  let heat;
  if (span <= 400) {
    const weeks = [];
    for (let w = monday(from); w <= to; w = addDays(w, 7)) {
      weeks.push(WEEKDAYS.map((_, i) => { const d = addDays(w, i); return d < from || d > to ? null : { d, mins: perDay[d] ? perDay[d].mins : 0, plays: perDay[d] ? perDay[d].plays : 0 }; }));
    }
    heat = { kind: "days", weeks, max: Math.max(0, ...days.map((d) => perDay[d].mins)) };
  } else {
    const cells = {};
    for (const d of days) cells[d.slice(0, 7)] = (cells[d.slice(0, 7)] || 0) + perDay[d].mins;
    const years = [];
    for (let y = +from.slice(0, 4); y <= +to.slice(0, 4); y++) years.push(String(y));
    heat = { kind: "months", years, cells, max: Math.max(0, ...Object.values(cells)) };
  }

  /* seen again: films and episodes played on a later day than their first play */
  const again = rows.filter((r) => r.again).map((r) => {
    const eps = {};
    for (const p of r.plays) if (p.again) eps[p.ep] = (eps[p.ep] || 0) + 1;
    const top = best(Object.entries(eps), ([, n]) => n), repeats = r.plays.filter((p) => p.again);
    return { title: r.t.title, poster: r.t.poster || "", type: r.t.type, n: r.again, mins: r.again * r.t.mins,
      first: repeats[0].d, last: repeats[repeats.length - 1].d,
      episodes: Object.keys(eps).length, top: r.t.type === "tv" && top ? top[0] : "", times: r.t.type === "tv" ? 0 : new Set(r.t.all.filter((p) => p.d <= to).map((p) => p.d)).size };
  }).sort((a, b) => b.n - a.n || b.mins - a.mins);

  /* faces: cast who turn up in the most different titles */
  const cast = new Map();
  for (const r of rows) for (const name of r.t.cast || []) {
    const c = cast.get(name) || cast.set(name, { name, mins: 0, rows: [], in: new Set() }).get(name);
    c.mins += r.mins; c.rows.push(r); c.in.add(r.t.title);
  }
  const faces = [...cast.values()].filter((c) => c.in.size > 1).sort((a, b) => b.in.size - a.in.size || b.mins - a.mins).slice(0, 8)
    .map((c) => ({ name: c.name, titles: c.in.size, mins: c.mins, in: [...c.in], poster: c.rows[0].t.poster || "" }));

  const depth = DEPTHS.map(([lo, hi, label]) => ({ label, series: tv.filter((r) => r.n >= lo && r.n <= hi).length }));

  const audience = AUDIENCES.map(([name, list]) => ({ name, mins: sum(rows.filter((r) => list.includes(r.t.rating)), (r) => r.mins) }));
  audience.push({ name: "Not rated", mins: mins - sum(audience, (a) => a.mins) });

  const byDecade = {};
  const ages = [];
  for (const r of rows) if (r.t.year) {
    const dec = Math.floor(r.t.year / 10) * 10;
    const d = byDecade[dec] || (byDecade[dec] = { decade: dec, mins: 0, titles: 0 });
    d.mins += r.mins; d.titles++;
    for (const p of r.plays) ages.push(Math.max(0, +p.d.slice(0, 4) - r.t.year));
  }
  ages.sort((a, b) => a - b);
  const decades = Object.values(byDecade).sort((a, b) => a.decade - b.decade);

  // A series given one episode ever, and not in the last two weeks on file (it may yet go on).
  /* Dropped after one episode: a series played in this period that has one play in the whole history.
     One started in the last two weeks on file is left out; it may only just have begun. */
  const once = tv.filter((r) => r.t.all.length === 1 && between(r.first, P.last) > 14).sort((a, b) => (a.first < b.first ? 1 : -1));

  const seasons = MONTHS.map((name) => ({ name, mins: 0 }));
  for (const d of days) seasons[+d.slice(5, 7) - 1].mins += perDay[d].mins;

  return { from, to, unit, rows, totals, time, genres, weekdays, seasons, heat, again, faces, depth, audience, decades,
    style: styleOf(rows, totals, perDay, days, once),
    age: ages.length ? ages[Math.floor((ages.length - 1) / 2)] : null,
    records: records(P, rows, perDay, days, from, to, { again, faces, unit, once }) };
}

/* The watching style: six habits, each measured as a share and set against the level at which it
   starts to be the story; the one furthest past its level names the style. */
const pct = (x) => Math.round(x * 100) + "%";
const STYLES = [
  ["marathon", 0.4, "The Marathoner", (x) => `${pct(x)} of episodes came three or more to a day.`, "of episodes came 3+ a day"],
  ["sampler", 0.35, "The Sampler", (x) => `${pct(x)} of series were dropped after one episode.`, "of series dropped after one episode"],
  ["again", 0.12, "The Rewatcher", (x) => `${pct(x)} of plays were second helpings.`, "of plays were repeats"],
  ["regular", 0.5, "The Regular", (x) => `Something played on ${pct(x)} of days.`, "of days had a play"],
  ["films", 0.5, "The Film Buff", (x) => `Films were ${pct(x)} of the hours.`, "of hours were films"],
  ["loyal", 0.6, "The Loyalist", (x) => `Five series took ${pct(x)} of the TV hours.`, "of TV hours on five series"],
];
function styleOf(rows, totals, perDay, days, once) {
  const tv = rows.filter((r) => r.t.type === "tv");
  const tvMins = tv.reduce((a, r) => a + r.mins, 0);
  let sittings = 0;
  for (const d of days) for (const [r, n] of perDay[d].by) if (r.t.type === "tv" && n >= 3) sittings += n;
  const v = {
    marathon: totals.episodes ? sittings / totals.episodes : 0,
    sampler: tv.length > 5 ? once.length / tv.length : 0,
    again: totals.plays ? totals.again / totals.plays : 0,
    regular: totals.span ? totals.activeDays / totals.span : 0,
    films: totals.mins ? (totals.mins - tvMins) / totals.mins : 0,
    loyal: tv.length > 5 ? tv.slice(0, 5).reduce((a, r) => a + r.mins, 0) / tvMins : 0,
  };
  const scores = STYLES.map(([id, level, name, line, label]) => ({ id, name, label, value: v[id], level, line: line(v[id]) }));
  const top = best(scores, (x) => x.value / x.level);
  return { id: top.id, name: top.name, line: top.line, scores };
}

/* The records: each is { id, label, title, poster, big, line }, and only the ones that happened. */
function records(P, rows, perDay, days, from, to, made) {
  const out = [];
  const add = (id, label, r, big, line, title) => out.push({ id, label, title: title !== undefined ? title : r ? r.t.title : "", poster: r ? r.t.poster || "" : "", big, line });
  if (!rows.length) return out;
  const tv = rows.filter((r) => r.t.type === "tv");
  const units = (r) => count(r.n, r.t.type === "tv" ? "episode" : "play");

  const top = rows[0];
  add("most", "Most watched", top, hours(top.mins), `${units(top)}, ${fmtMonths(top.first, top.last)}`);

  let binge = null;
  for (const d of days) for (const [r, n] of perDay[d].by) {
    if (r.t.type === "tv" && n >= 3 && (!binge || n > binge.n || (n === binge.n && r.t.mins > binge.r.t.mins))) binge = { r, n, d };
  }
  if (binge) add("binge", "Biggest binge", binge.r, count(binge.n, "episode"), `in one day, ${fmtDay(binge.d)}`);

  // The most episodes of one series inside any seven days in a row.
  let week = null;
  for (const r of tv) {
    for (let i = 0, j = 0; j < r.plays.length; j++) {
      while (between(r.plays[i].d, r.plays[j].d) > 6) i++;
      if (!week || j - i + 1 > week.n) week = { r, n: j - i + 1, a: r.plays[i].d, b: r.plays[j].d };
    }
  }
  if (week && week.n >= 5 && week.a !== week.b && !(binge && week.n === binge.n)) {
    add("week", "Tore through", week.r, count(week.n, "episode"), `in ${count(between(week.a, week.b) + 1, "day")}, ${fmtSpan(week.a, week.b)}`);
  }

  const bigDay = best(days, (d) => perDay[d].mins);
  if (bigDay && perDay[bigDay].plays > 1 && !(binge && binge.d === bigDay && perDay[bigDay].by.size === 1)) {
    const lead = best(perDay[bigDay].by, ([r, n]) => n * r.t.mins), others = perDay[bigDay].by.size - 1;
    add("day", "Biggest day", lead[0], hours(perDay[bigDay].mins),
      `${fmtDay(bigDay)}: ${lead[0].t.title}${lead[1] > 1 ? " ×" + lead[1] : ""}${others ? " and " + count(others, "other") : ""}`);
  }

  let run = null, start = null, prev = null;
  for (const d of days) {
    if (prev === null || between(prev, d) !== 1) start = d;
    const len = between(start, d) + 1;
    if (!run || len > run.len) run = { len, start, end: d };
    prev = d;
  }
  if (run && run.len >= 3) {
    const inRun = days.filter((d) => d >= run.start && d <= run.end), lead = mostOn(perDay, inRun);
    add("streak", "Longest streak", lead, count(run.len, "day") + " in a row", `${fmtSpan(run.start, run.end)}, mostly ${lead.t.title}`);
  }

  let gap = null;
  for (let i = 1; i < days.length; i++) {
    const off = between(days[i - 1], days[i]) - 1;
    if (off >= 7 && (!gap || off > gap.off)) gap = { off, a: addDays(days[i - 1], 1), b: addDays(days[i], -1), back: days[i] };
  }
  if (gap) {
    const lead = mostOn(perDay, [gap.back]);
    add("break", "Longest break", lead, howLong(gap.off) + " off", `${fmtSpan(gap.a, gap.b)}, back with ${lead.t.title}`);
  }

  if (made.unit === "month" || made.unit === "year") {
    const months = {};
    for (const d of days) (months[d.slice(0, 7)] || (months[d.slice(0, 7)] = [])).push(d);
    const keys = Object.keys(months);
    if (keys.length >= 3) {
      const m = best(keys, (k) => months[k].reduce((a, d) => a + perDay[d].mins, 0)), lead = mostOn(perDay, months[m]);
      add("month", "Biggest month", lead, hours(months[m].reduce((a, d) => a + perDay[d].mins, 0)), `${fmtMonth(m + "-01")}, mostly ${lead.t.title}`);
    }
  }

  const haul = best(tv.filter((r) => r.n >= 5 && between(r.first, r.last) >= 60), (r) => between(r.first, r.last));
  if (haul) add("haul", "Longest haul", haul, howLong(between(haul.first, haul.last)), `${count(haul.n, "episode")}, ${fmtMonths(haul.first, haul.last)}`);

  const re = made.again[0];
  if (re) {
    const r = rows.find((x) => x.t.title === re.title && x.t.type === re.type);
    if (re.type === "tv") add("again", "Most rewatched", r, count(re.n, "episode"), `watched again, ${fmtMonths(re.first, re.last)}`);
    else add("again", "Most rewatched", r, count(re.times, "time"), `in all, latest ${fmtMonth(re.last)}`);
  }

  const once = made.once;
  if (once.length) add("once", "One and done", once[0], count(once.length, "series", "series"), `one episode each, never again. Latest: ${once[0].t.title}`, "");

  const rated = rows.filter((r) => r.t.imdb && r.mins >= 120);
  const good = best(rated, (r) => r.t.imdb * 1e6 + r.mins);
  if (good) add("best", "Best reviewed", good, "IMDb " + good.t.imdb.toFixed(1), units(good));
  // Guilty means it was gone back to: a film played twice, a series given four episodes.
  const guilty = best(rated.filter((r) => r.t.imdb < 6.5 && !KIDS.includes(r.t.rating) && r !== good && r.n >= (r.t.type === "tv" ? 4 : 2)), (r) => -r.t.imdb * 1e6 + r.mins);
  if (guilty) add("guilty", "Guilty pleasure", guilty, "IMDb " + guilty.t.imdb.toFixed(1), `${hours(guilty.mins)} of it anyway`);

  const early = best(rows.filter((r) => isDay(r.t.released) && r.t.all[0].d >= from && between(r.t.released, r.t.all[0].d) >= 0 && between(r.t.released, r.t.all[0].d) <= 7),
    (r) => -between(r.t.released, r.t.all[0].d) * 1e6 + ms(r.first) / DAY);
  if (early) {
    const wait = between(early.t.released, early.t.all[0].d);
    add("early", "Couldn’t wait", early, wait ? `Day ${wait + 1}` : "Day one", `released ${fmtDay(early.t.released)}`);
  }

  if (rows.length >= 5) {
    const old = best(rows.filter((r) => r.t.year), (r) => -r.t.year * 1e6 + r.mins);
    if (old) add("old", "Oldest", old, String(old.t.year), `watched ${fmtMonth(old.last)}`);
  }

  const face = made.faces[0];
  if (face) add("face", "Most-seen face", { t: { title: face.name, poster: face.poster } }, count(face.titles, "title"), face.in.slice(0, 3).join(", ") + (face.in.length > 3 ? "…" : ""));

  if (P.first && from <= P.first && to >= P.first && made.unit === "year") {
    const lead = mostOn(perDay, [P.first]);
    if (lead) add("first", "First on record", lead, fmtDay(P.first), "where the history starts");
  }
  return out;
}

/* What was played on this calendar day in earlier years, newest year first; only the plays from
   `from` to `to` when those are given. */
function onThisDay(P, today, from, to) {
  const years = {};
  for (const t of P.titles) for (const p of t.all) {
    if (p.d.slice(5) !== today.slice(5) || p.d >= today) continue;
    if ((from && p.d < from) || (to && p.d > to)) continue;
    const y = years[p.d.slice(0, 4)] || (years[p.d.slice(0, 4)] = new Map());
    y.set(t, (y.get(t) || 0) + 1);
  }
  return Object.keys(years).sort().reverse().map((y) => ({ year: y, items: [...years[y]].sort((a, b) => b[1] * b[0].mins - a[1] * a[0].mins)
    .map(([t, n]) => ({ title: t.title, poster: t.poster || "", type: t.type, n })) }));
}

/* How far a series got, going by the episodes on file. A title may carry `eps`, the number of
   episodes in each season ({"1": 10, "2": 8}), and `seasons`, how many seasons exist. Returns null for
   a film (no export says how far a film was played), for a series with no episode on file that
   names its season, and when there is nothing to judge by. Otherwise:
     season, ep   the latest season with a play, and the highest episode number played in it (null when
                  the service's export names episodes without numbering them)
     seen, of     the different episodes of that season on file, and how many it has (null: not known)
     more         seasons after it (season numbers can have gaps, so these are counted, not subtracted)
     done         true when that season's last episode was played and no season follows
     share        the part watched, 0 to 1: of all the episodes when counts are known, else of the seasons
     fresh        true when the last play is within 45 days of `today`: still being watched, not dropped
     label, text  a few characters for a tile ("S2 E4/10", "S2 4/10", "S1 of 3") and a sentence for a tooltip
   Plays on a service that was never imported are not known, so "unfinished" means "as far as the
   history on file shows". */
function progress(t, today) {
  if (t.type !== "tv") return null;
  const played = new Map();                                         // season -> { names, top }
  for (const p of t.all) {
    const m = /^(?:S(\d+)(?: |$))?(?:E(\d+)\b)?/.exec(p.ep);
    if (!p.ep || m[1] === "0" || (!m[1] && !m[2])) continue;        // a special, or neither a season nor a number
    const s = +(m[1] || 1);
    const row = played.get(s) || played.set(s, { names: new Set(), top: null }).get(s);
    row.names.add(m[2] ? "E" + m[2] : p.ep);
    if (m[2]) row.top = Math.max(row.top || 0, +m[2]);
  }
  if (!played.size) return null;
  const counts = Object.entries(t.eps || {}).map(([s, n]) => [+s, +n]).filter(([s, n]) => s > 0 && n > 0);
  const season = Math.max(...played.keys()), ep = played.get(season).top, seen = played.get(season).names.size;
  const of = (counts.find(([s]) => s === season) || [])[1] || null;
  // Seasons after it: those listed with a count, or, when the counts are missing or stop short of the
  // catalog's number of seasons, that number less the seasons up to this one.
  const upTo = counts.length ? counts.filter(([s]) => s <= season).length + (of === null ? 1 : 0) : season;
  const more = Math.max(counts.filter(([s]) => s > season).length, (+t.seasons || 0) - upTo, 0);
  const last = Math.max(season, ...counts.map(([s]) => s), +t.seasons || 0);
  const short = of !== null && !(ep >= of || seen >= of);           // stopped inside the season
  if (!short && !more && of === null) return null;                  // nothing says where the season ends
  // The part watched. With a count for every season: episodes reached over all episodes. With counts
  // for only some: the average over the seasons, a played season of unknown length taken as half
  // seen. With no counts at all: the seasons reached over the seasons there are.
  const got = (s, n) => Math.min(n, played.has(s) ? Math.max(played.get(s).names.size, played.get(s).top || 0) : 0);
  const total = counts.reduce((a, [, n]) => a + n, 0), all = upTo + more;
  const unsized = [...played.keys()].filter((s) => !counts.some(([c]) => c === s)).length;
  const share = !(short || more) ? 1
    : !counts.length ? season / last
    : counts.length >= all ? counts.reduce((a, [s, n]) => a + got(s, n), 0) / total
    : (counts.reduce((a, [s, n]) => a + got(s, n) / n, 0) + unsized / 2) / all;
  const latest = t.all[t.all.length - 1].d, fresh = isDay(today) && between(latest, today) <= 45;
  const after = more ? `; ${more} more season${more === 1 ? "" : "s"} after it` : "";
  const label = !short ? `S${season} of ${last}` : ep ? `S${season} E${ep}/${of}` : `S${season} ${seen}/${of}`;
  const text = short ? (ep ? `${fresh ? "Watching" : "Left at"} season ${season}, episode ${ep} of ${of}${after}`
      : `${fresh ? "Watching" : "Left in"} season ${season}: ${seen} of ${of} episodes${after}`)
    : more ? `${fresh ? "Up to" : "Stopped after"} season ${season} of ${last}` : "Finished";
  return { season, ep, seen, of, more, done: !short && !more, share: Math.max(0, Math.min(1, share)), fresh, label, text };
}

/* The watch history itself: every play, newest first, gathered a month or a week at a time and, inside
   each, into one entry per title (most recently played first). `days` is the number of days in the group
   with at least one play, and `span` the number of days the group covers: every day of the month or
   week, or, for the one still running on `today`, the days so far (never fewer than up to its latest
   play). Minutes over `span` is the true daily average. `codes` keeps only those services; empty or
   missing keeps them all. A series left unfinished (see progress) carries that as `left` on its
   newest entry only: the place where it was left. */
const LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/* Every day of a week (from its Monday) or of a month ("YYYY-MM"), in order. */
function periodDays(key, weekly) {
  const first = weekly ? key : key + "-01";
  const n = weekly ? 7 : new Date(Date.UTC(+key.slice(0, 4), +key.slice(5, 7), 0)).getUTCDate();
  return Array.from({ length: n }, (_, i) => addDays(first, i));
}
function history(P, unit, codes, today) {
  const weekly = unit === "week", keyOf = weekly ? monday : (d) => d.slice(0, 7);
  const groups = new Map();
  for (const t of P.titles) for (const p of t.all) {
    if (codes && codes.length && !codes.includes(p.code)) continue;
    const k = keyOf(p.d);
    const g = groups.get(k) || groups.set(k, { key: k, mins: 0, plays: 0, days: new Map(), by: new Map() }).get(k);
    g.mins += t.mins; g.plays++; g.days.set(p.d, (g.days.get(p.d) || 0) + t.mins);
    const it = g.by.get(t) || g.by.set(t, { key: t.key, title: t.title, poster: t.poster || "", type: t.type, n: 0, mins: 0,
      first: p.d, last: p.d, codes: [], plays: [] }).get(t);
    it.n++; it.mins += t.mins;
    if (p.d < it.first) it.first = p.d;
    if (p.d > it.last) it.last = p.d;
    if (!it.codes.includes(p.code)) it.codes.push(p.code);
    it.plays.unshift({ d: p.d, ep: p.ep, code: p.code, again: p.again });      // t.all is oldest first
  }
  const placed = new Set();
  return [...groups.keys()].sort().reverse().map((k) => {
    const g = groups.get(k);
    for (const [t, it] of g.by) {
      if (placed.has(t)) continue;
      placed.add(t);
      const p = progress(t, today);
      if (p && !p.done) it.left = p;
    }
    const items = [...g.by.values()].sort((a, b) => (a.last < b.last ? 1 : a.last > b.last ? -1 : b.n - a.n || a.title.localeCompare(b.title)));
    const all = periodDays(k, weekly), latest = [...g.days.keys()].sort().pop();
    const end = isDay(today) ? (today > latest ? today : latest) : all[all.length - 1];
    return { key: k, name: weekly ? fmtSpan(k, addDays(k, 6)) : `${LONG_MONTHS[+k.slice(5, 7) - 1]} ${k.slice(0, 4)}`,
      mins: g.mins, plays: g.plays, days: g.days.size, span: all.filter((d) => d <= end).length, titles: items.length, items,
      cal: all.map((d) => ({ d, mins: g.days.get(d) || 0 })) };
  });
}

/* Where one notch of a wheel mouse takes the Watch History page, which snaps to the start of each
   month. `stops` are the snap positions in order (the page top first), `from` is where the page is (or
   is already gliding to), `turn` is how far the notch would scroll it, `down` its direction and `height`
   the window's. Returns the position to glide to, or null to let the wheel scroll as usual, which is
   right only inside a month taller than the window, where the page can rest anywhere short of the
   month's end. Going down that is: scroll freely, then the month's end, then the next month; going up,
   freely while there is room, else the start of the month. */
function wheelStep(stops, from, turn, down, height) {
  const after = (y) => stops.find((p) => p > y + 2);
  if (down) {
    const next = after(from);
    if (next === undefined) return null;
    const rest = next - height;               // the lowest place inside a tall month where the page can rest
    if (from + turn <= rest) return null;
    return from < rest - 60 ? rest : next;
  }
  const start = [...stops].reverse().find((p) => p < from - 2);
  if (start === undefined) return null;
  const rest = after(start) - height;
  return from <= rest - 30 && from - turn >= start ? null : start;
}

const api = { wheelStep, progress, history, PRESETS, MONTHS, WEEKDAYS, range, prepare, compute, onThisDay, unitFor, buckets, hours, howLong, count, fmtDay, fmtMonth, fmtSpan, isDay, addDays, between };
if (typeof module === "object" && module.exports) module.exports = api;
else root.Tally = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
