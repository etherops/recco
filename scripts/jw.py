"""Thin client for the public JustWatch GraphQL endpoint (stdlib only).

Used to pull each streaming service's US catalog and to look up metadata for
titles in the watch history. No account, key, or personal data is sent.
"""
import json
import os
import time
import urllib.error
import urllib.request

URL = "https://apis.justwatch.com/graphql"
# RECCO_OFFLINE=1 refuses every request before it is made (the demo build runs this way).
OFFLINE = bool(os.environ.get("RECCO_OFFLINE"))

GENRES = {
    "act": "Action & Adventure", "ani": "Animation", "cmy": "Comedy",
    "crm": "Crime", "doc": "Documentary", "drm": "Drama", "eur": "Made in Europe",
    "fml": "Kids & Family", "fnt": "Fantasy", "hrr": "Horror", "hst": "History",
    "msc": "Music & Musical", "rly": "Reality TV", "rma": "Romance",
    "scf": "Science-Fiction", "spt": "Sport", "trl": "Mystery & Thriller",
    "war": "War & Military", "wsn": "Western",
}

# JustWatch package code -> name shown in the app, in display order. All eight codes were
# checked against the live service on 2026-12-15.
SERVICES = {
    "amp": "Prime", "nfx": "Netflix", "hlu": "Hulu", "dnp": "Disney+", "mxx": "HBO Max",
    "atp": "Apple TV+", "pmp": "Paramount+", "pct": "Peacock",
}
# Some services list their offers under tier codes rather than the code the catalog filter takes.
OFFER_ALIASES = {"ppe": "pmp", "ppp": "pmp", "pcp": "pct"}
# Rent-or-buy stores -> the service whose app sells them. A title there costs extra on top of
# the subscription. Codes checked against the live service on 2026-12-15.
STORES = {"amz": "amp", "itu": "atp"}
# Add-on subscription channels sold inside a service: a second monthly subscription taken in the
# parent's app (Amazon Channels in Prime Video, Apple TV Channels in the Apple TV app). Channel
# package code -> {"parent": service code, "name": the channel's name}. A title on a channel is
# neither included with the parent nor a rental; slim() puts it under "channels". Read from the
# live service on 2026-12-15 (every channel with 25 titles or more, biggest first per parent);
# regenerate with `python3 scripts/channels.py`, which explains how they are recognised.
CHANNELS = {
    "aho": {"parent": "amp", "name": "HBO Max"},
    "asf": {"parent": "amp", "name": "Shout! Factory"},
    "cev": {"parent": "amp", "name": "Cineverse"},
    "hwy": {"parent": "amp", "name": "Howdy"},
    "aep": {"parent": "amp", "name": "MGM+"},
    "cra": {"parent": "amp", "name": "Crunchyroll"},
    "mtp": {"parent": "amp", "name": "Midnight Pulp"},
    "azp": {"parent": "amp", "name": "AMC+"},
    "app": {"parent": "amp", "name": "Paramount+"},
    "adp": {"parent": "amp", "name": "Discovery+"},
    "afa": {"parent": "amp", "name": "Fandor"},
    "inx": {"parent": "amp", "name": "IndieFlix Shorts"},
    "ahm": {"parent": "amp", "name": "Hallmark+"},
    "hma": {"parent": "amp", "name": "Hallmark TV"},
    "asb": {"parent": "amp", "name": "Screambox"},
    "qcs": {"parent": "amp", "name": "Qello Concerts by Stingray"},
    "mse": {"parent": "amp", "name": "MovieSphere+"},
    "alg": {"parent": "amp", "name": "Lionsgate+"},
    "ufc": {"parent": "amp", "name": "UP Faith & Family"},
    "pbd": {"parent": "amp", "name": "PBS Documentaries"},
    "asd": {"parent": "amp", "name": "Shudder"},
    "avp": {"parent": "amp", "name": "ViX Premium"},
    "dfa": {"parent": "amp", "name": "DocuramaFilms"},
    "sxc": {"parent": "amp", "name": "ScreenPix"},
    "dva": {"parent": "amp", "name": "Dove"},
    "ipx": {"parent": "amp", "name": "IndiePix Unlimited"},
    "saz": {"parent": "amp", "name": "Starz"},
    "amu": {"parent": "amp", "name": "MUBI"},
    "gpx": {"parent": "amp", "name": "Great American Pure Flix"},
    "kca": {"parent": "amp", "name": "Kocowa"},
    "msa": {"parent": "amp", "name": "Magnolia Selects"},
    "lia": {"parent": "amp", "name": "Lifetime Movie Club"},
    "abb": {"parent": "amp", "name": "BritBox"},
    "xiv": {"parent": "amp", "name": "Xive TV Documentaries"},
    "afc": {"parent": "amp", "name": "France Channel"},
    "abt": {"parent": "amp", "name": "Amebatv"},
    "avl": {"parent": "amp", "name": "Apple TV"},
    "flm": {"parent": "amp", "name": "Film Movement Plus"},
    "acs": {"parent": "amp", "name": "CuriosityStream"},
    "sco": {"parent": "amp", "name": "Sony Pictures Core"},
    "ahv": {"parent": "amp", "name": "HISTORY Vault"},
    "dka": {"parent": "amp", "name": "Dekkoo"},
    "hya": {"parent": "amp", "name": "Hi-YAH"},
    "ars": {"parent": "amp", "name": "Strand Releasing"},
    "aac": {"parent": "amp", "name": "AcornTV"},
    "apm": {"parent": "amp", "name": "PBS Masterpiece"},
    "vpy": {"parent": "amp", "name": "Viaplay"},
    "acn": {"parent": "amp", "name": "Cinemax"},
    "ktc": {"parent": "amp", "name": "Kartoon Channel"},
    "eba": {"parent": "amp", "name": "Echoboom"},
    "bwa": {"parent": "amp", "name": "Best Westerns Ever"},
    "afm": {"parent": "amp", "name": "Full Moon"},
    "ame": {"parent": "amp", "name": "MZ Choice"},
    "aga": {"parent": "amp", "name": "Gaia"},
    "abf": {"parent": "amp", "name": "BFI Player"},
    "awt": {"parent": "amp", "name": "Wonder Project"},
    "hda": {"parent": "amp", "name": "Hidive"},
    "avt": {"parent": "amp", "name": "RetroCrush"},
    "ace": {"parent": "amp", "name": "Cohen Media"},
    "apt": {"parent": "amp", "name": "Aspire TV"},
    "dox": {"parent": "amp", "name": "Dox"},
    "abk": {"parent": "amp", "name": "ALLBLK"},
    "ccl": {"parent": "amp", "name": "The Coda Collection"},
    "wag": {"parent": "amp", "name": "Warriors and Gangsters"},
    "afs": {"parent": "amp", "name": "Fuse+"},
    "mna": {"parent": "amp", "name": "Monsters and Nightmares"},
    "ykt": {"parent": "amp", "name": "Yipee Kids TV"},
    "hta": {"parent": "amp", "name": "Here TV"},
    "ful": {"parent": "amp", "name": "FUEL TV+"},
    "tsf": {"parent": "amp", "name": "The Surf Network"},
    "mqa": {"parent": "amp", "name": "Marquee TV"},
    "afb": {"parent": "amp", "name": "FILMBOX+ Now"},
    "pbl": {"parent": "amp", "name": "PBS Living"},
    "bha": {"parent": "amp", "name": "Broadway HD"},
    "afr": {"parent": "amp", "name": "Demand Africa"},
    "apk": {"parent": "amp", "name": "PBS Kids"},
    "vmc": {"parent": "amp", "name": "Vemox Cine"},
    "dok": {"parent": "amp", "name": "Doki"},
    "amn": {"parent": "amp", "name": "Magnolia Network"},
    "atg": {"parent": "amp", "name": "The Great Courses"},
    "pbo": {"parent": "amp", "name": "Pinoy Box Office"},
    "pxl": {"parent": "amp", "name": "PixL"},
    "atv": {"parent": "amp", "name": "ShortsTV"},
    "ica": {"parent": "amp", "name": "Indie Club"},
    "ssl": {"parent": "amp", "name": "Sensical"},
    "ahs": {"parent": "amp", "name": "Hopster"},
    "kda": {"parent": "amp", "name": "Kidstream"},
    "xlt": {"parent": "amp", "name": "XLTV"},
    "myo": {"parent": "amp", "name": "MyOutdoor TV"},
    "bst": {"parent": "amp", "name": "Best tv ever"},
    "pfa": {"parent": "amp", "name": "Passionflix"},
    "rla": {"parent": "amp", "name": "REELZ+"},
    "cfa": {"parent": "amp", "name": "Cinefest"},
    "scl": {"parent": "amp", "name": "Stingray Classica"},
    "tmm": {"parent": "amp", "name": "Tastemade"},
    "bob": {"parent": "amp", "name": "Best of British Tv"},
    "f1a": {"parent": "amp", "name": "FOX One"},
    "dda": {"parent": "amp", "name": "Daring Docs"},
    "foa": {"parent": "amp", "name": "Food Matters"},
    "nel": {"parent": "amp", "name": "NextUp Comedy"},
    "atu": {"parent": "amp", "name": "Toku"},
    "adz": {"parent": "amp", "name": "Stingray Djazz"},
    "cgh": {"parent": "amp", "name": "Carnegie Hall+"},
    "rya": {"parent": "amp", "name": "Revry"},
    "cul": {"parent": "amp", "name": "Curiosity University"},
    "ado": {"parent": "amp", "name": "DocuBay"},
    "try": {"parent": "amp", "name": "True Royalty"},
    "szt": {"parent": "atp", "name": "Starz"},
    "hmc": {"parent": "atp", "name": "Hallmark+"},
    "bba": {"parent": "atp", "name": "Britbox"},
    "ufa": {"parent": "atp", "name": "UP Faith & Family"},
    "ena": {"parent": "atp", "name": "Eros Now Select"},
    "ppa": {"parent": "atp", "name": "Paramount Plus"},
    "sua": {"parent": "atp", "name": "Shudder"},
    "aat": {"parent": "atp", "name": "AMC Plus"},
    "sxa": {"parent": "atp", "name": "ScreenPix"},
    "lma": {"parent": "atp", "name": "Lifetime Movie Club"},
    "bsa": {"parent": "atp", "name": "BBC Select"},
    "csa": {"parent": "atp", "name": "CuriosityStream"},
    "hva": {"parent": "atp", "name": "HISTORY Vault"},
    "acr": {"parent": "atp", "name": "Acorn TV"},
    "cma": {"parent": "atp", "name": "Cinemax"},
    "aec": {"parent": "atp", "name": "A&E Crime Central"},
    "alb": {"parent": "atp", "name": "ALLBLK"},
    "oua": {"parent": "atp", "name": "OUTtv"},
    "tma": {"parent": "atp", "name": "Tastemade"},
    "ifc": {"parent": "atp", "name": "IFC Films Unlimited"},
    "cha": {"parent": "atp", "name": "Carnegie Hall+"},
}

NODE_FIELDS = """
  id objectType
  content(country: $country, language: $language) {
    title originalReleaseYear originalReleaseDate shortDescription
    genres { shortName } ageCertification runtime posterUrl fullPath
    scoring { imdbScore imdbVotes tmdbScore tmdbPopularity tomatoMeter }
    externalIds { imdbId }
    credits { role name }
  }
  offers(country: $country, platform: WEB, filter: {packages: %s}) {
    monetizationType retailPriceValue standardWebURL package { shortName }
  }
  ... on Show { totalSeasonCount }
""" % json.dumps(list(SERVICES) + list(OFFER_ALIASES) + list(STORES) + list(CHANNELS))

TITLE_QUERY = (
    "query N($id: ID!, $country: Country!, $language: Language!) {"
    " node(id: $id) { ... on MovieOrShow {" + NODE_FIELDS + "} } }"
)

QUERY = (
    "query P($country: Country!, $language: Language!, $first: Int!, $after: String,"
    " $filter: TitleFilter, $sortBy: PopularTitlesSorting!) {"
    " popularTitles(country: $country, first: $first, after: $after, filter: $filter, sortBy: $sortBy) {"
    " totalCount pageInfo { endCursor hasNextPage } edges { node {" + NODE_FIELDS + "} } } }"
)


REQUESTS = 0       # requests sent by this process, retries included
PAGE = 100         # titles a request, the most the source gives
CEILING = None     # when set, the count REQUESTS may not pass: the next request is refused, not sent
BLOCKED = (403, 429)  # the source refusing us: never retried, the caller stops


class OverBudget(Exception):
    """The next request would pass CEILING; it was not sent."""


def count():
    """Count one request that is about to be sent, or refuse it at the ceiling."""
    global REQUESTS
    if CEILING is not None and REQUESTS >= CEILING:
        raise OverBudget(f"the request budget is spent ({REQUESTS} sent)")
    REQUESTS += 1


def post(variables, retries=4, query=QUERY, field="popularTitles"):
    """Send one query; returns data[field], or the whole of data when field is None."""
    if OFFLINE:
        raise OSError("offline: RECCO_OFFLINE is set, no request was made")
    body = json.dumps({"query": query, "variables": variables}).encode()
    req = urllib.request.Request(
        URL, data=body,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
    )
    last = None
    for attempt in range(retries):
        count()
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                data = json.loads(r.read())
            if "errors" in data and not data.get("data"):
                raise RuntimeError(str(data["errors"])[:300])
            return data["data"] if field is None else data["data"][field]
        except urllib.error.HTTPError as e:
            if e.code in BLOCKED:
                raise
            last = e
        except Exception as e:  # network hiccup: back off and retry
            last = e
        time.sleep(2 * (attempt + 1))
    raise last


def popular(flt, first=PAGE, after="", sort="POPULAR"):
    return post({
        "country": "US", "language": "en", "first": first, "after": after,
        "sortBy": sort, "filter": flt,
    })


def title(tid):
    """One title by its JustWatch id, as a slim record; None if the source no longer has it."""
    node = post({"id": tid, "country": "US", "language": "en"}, query=TITLE_QUERY, field="node")
    return slim(node) if node and node.get("id") else None


SEASONS_QUERY = (
    "query E($id: ID!, $country: Country!, $language: Language!) {"
    " node(id: $id) { ... on Show { seasons { totalEpisodeCount"
    " content(country: $country, language: $language) { seasonNumber } } } } }"
)


def episode_counts(tid):
    """{season number: episode count} for one show by its JustWatch id ("ts..."). Specials
    (season 0) and seasons with no episodes listed are left out; {} when nothing comes back
    (a film id, or an id the source does not know)."""
    node = post({"id": tid, "country": "US", "language": "en"}, query=SEASONS_QUERY, field="node")
    out = {}
    for s in (node or {}).get("seasons") or []:
        number = (s.get("content") or {}).get("seasonNumber")
        eps = s.get("totalEpisodeCount")
        if isinstance(number, int) and number > 0 and isinstance(eps, int) and eps > 0:
            out[number] = eps
    return dict(sorted(out.items()))


def slim(node):
    """Flatten a JustWatch node into the record shape the rest of recco uses."""
    c = node.get("content") or {}
    sc = c.get("scoring") or {}
    credits = c.get("credits") or []
    # services: included with the subscription, {service code: link}.
    # extra: costs more on top, {service code: {"url", "rent", "buy"}} with the lowest price of each kind.
    # channels: a second subscription taken inside the service,
    #   {service code: [{"code", "name", "url"}, one per channel, by name]}.
    services, extra, channels = {}, {}, {}
    for o in node.get("offers") or []:
        code = (o.get("package") or {}).get("shortName")
        kind = o.get("monetizationType")
        if code in CHANNELS:
            if kind == "FLATRATE":
                channels.setdefault(code, o.get("standardWebURL"))
            continue
        if kind in ("RENT", "BUY") and code in STORES:
            deal = extra.setdefault(STORES[code], {"url": o.get("standardWebURL")})
            price = o.get("retailPriceValue")
            if price is not None and price < deal.get(kind.lower(), float("inf")):
                deal[kind.lower()] = price
            continue
        code = OFFER_ALIASES.get(code, code)
        if kind == "FLATRATE" and code in SERVICES:
            services.setdefault(code, o.get("standardWebURL"))
    poster = c.get("posterUrl")
    return {
        "id": node["id"],
        "type": "movie" if node["objectType"] == "MOVIE" else "tv",
        "title": c.get("title"),
        "year": c.get("originalReleaseYear"),
        "released": c.get("originalReleaseDate"),
        "desc": c.get("shortDescription"),
        "genres": [g["shortName"] for g in (c.get("genres") or [])],
        "rating": c.get("ageCertification") or "",
        "runtime": c.get("runtime"),
        "seasons": node.get("totalSeasonCount"),
        "poster": ("https://images.justwatch.com" + poster.replace("{profile}", "s332").replace("{format}", "webp")) if poster else None,
        "jw": "https://www.justwatch.com" + c["fullPath"] if c.get("fullPath") else None,
        "imdb": sc.get("imdbScore"),
        "votes": sc.get("imdbVotes"),
        "tmdb": sc.get("tmdbScore"),
        "pop": sc.get("tmdbPopularity"),
        "rt": sc.get("tomatoMeter"),
        "imdb_id": (c.get("externalIds") or {}).get("imdbId"),
        "directors": [x["name"] for x in credits if x.get("role") == "DIRECTOR"][:3],
        "cast": [x["name"] for x in credits if x.get("role") == "ACTOR"][:6],
        "services": {c: services[c] for c in SERVICES if c in services},
        "extra": {c: extra[c] for c in SERVICES if c in extra},
        "channels": channel_offers(channels),
    }


def channel_offers(found):
    """{channel code: link} -> {parent service code: [{"code", "name", "url"}, sorted by name]}."""
    out = {}
    for code, url in found.items():
        c = CHANNELS[code]
        out.setdefault(c["parent"], []).append({"code": code, "name": c["name"], "url": url})
    return {p: sorted(out[p], key=lambda e: (e["name"].lower(), e["code"])) for p in SERVICES if p in out}
