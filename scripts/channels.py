"""Print a fresh jw.CHANNELS table: the add-on subscription channels sold inside Prime Video
("Amazon Channels") and inside the Apple TV app ("Apple TV Channels"), for the US.

    python3 scripts/channels.py        # about three requests; paste the output over jw.CHANNELS

JustWatch lists every package with `packages(country, platform)`. Most Amazon channels name
their parent in `addonParent` (shortName "amp"); some do not, and no Apple TV channel does, so
those are recognised by name ("... Amazon Channel", "... Apple TV channel"). A channel's titles
arrive as ordinary FLATRATE offers under the channel's own code. Channels with fewer than
MIN_TITLES titles (fitness, karaoke, sports passes with no catalog) are left out, and so is
"Prime Video with Ads", which is Prime itself.
"""
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import jw  # noqa: E402

MIN_TITLES = 25
NOT_CHANNELS = {"pva"}  # Amazon Prime Video with Ads: Prime itself, not an add-on
PATTERNS = {"amp": re.compile(r"\s*amazon channel\s*$", re.I), "atp": re.compile(r"\s*apple tv channel\s*$", re.I)}
PACKAGES = ("query Q($country: Country!) { packages(country: $country, platform: WEB, includeAddons: true) {"
            " shortName clearName technicalName monetizationTypes"
            " addonParent(country: $country, platform: WEB) { shortName } } }")


def parent_of(p):
    """The service a package is sold inside, or None when it is not a channel."""
    if p["shortName"] in NOT_CHANNELS or "FLATRATE" not in (p.get("monetizationTypes") or []):
        return None
    named = (p.get("addonParent") or {}).get("shortName")
    if named in PATTERNS:
        return named
    if named:
        return None
    return next((code for code, pat in PATTERNS.items() if pat.search(p["clearName"] or "")), None)


def table(packages, counts):
    """{code: {"parent", "name"}} for every channel with at least MIN_TITLES titles, by parent
    in jw.SERVICES order, then the biggest first."""
    rows = []
    for p in packages:
        parent = parent_of(p)
        if parent and (counts.get(p["shortName"]) or 0) >= MIN_TITLES:
            name = PATTERNS[parent].sub("", p["clearName"]).strip()
            rows.append((list(jw.SERVICES).index(parent), -counts[p["shortName"]], name.lower(), p["shortName"], parent, name))
    return {code: {"parent": parent, "name": name} for *_, code, parent, name in sorted(rows)}


def count(codes):
    """{code: titles offered FLATRATE}, a hundred packages a request."""
    out = {}
    for i in range(0, len(codes), 100):
        chunk = codes[i:i + 100]
        body = " ".join(f'c_{c}: popularTitles(country: $country, first: 1, filter: {{packages: ["{c}"],'
                        f' monetizationTypes: [FLATRATE]}}) {{ totalCount }}' for c in chunk)
        time.sleep(1.0)
        data = jw.post({"country": "US"}, retries=1, query="query Q($country: Country!) { " + body + " }", field=None)
        out.update({k[2:]: (v or {}).get("totalCount") for k, v in data.items()})
    return out


def main():
    packages = jw.post({"country": "US"}, retries=1, query=PACKAGES, field="packages")
    candidates = [p["shortName"] for p in packages if parent_of(p)]
    rows = table(packages, count(candidates))
    print("CHANNELS = {")
    for code, c in rows.items():
        print(f"    {json.dumps(code)}: {{\"parent\": {json.dumps(c['parent'])}, \"name\": {json.dumps(c['name'])}}},")
    print("}")


if __name__ == "__main__":
    main()
