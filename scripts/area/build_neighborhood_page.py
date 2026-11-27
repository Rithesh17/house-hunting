#!/usr/bin/env python3
import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
"""Generate dashboard/neighborhood/index.html, one article covering every neighborhood.

Numbers come from regions/jersey_city_crime.json (built by scripts/area/build_crime_model.py
from official data), so re-run this after rebuilding the crime model:
    py scripts/area/build_crime_model.py && py scripts/area/build_neighborhood_page.py
Section ids match the dashboard's links (/neighborhood/#<slug of the area name>).
"""
import collections
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
M = json.loads((ROOT / "regions" / "jersey_city_crime.json").read_text(encoding="utf-8"))
OUT = ROOT / "dashboard" / "neighborhood" / "index.html"

slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
esc = html.escape

# Hand-written descriptions (character, housing, transit). Crime figures are added below.
JC_AREAS = {
    "Downtown": {
        "intro": "Jersey City's oldest and most expensive area, on the Hudson waterfront facing Lower Manhattan. "
                 "It mixes 19th-century brownstone blocks around Hamilton Park, Van Vorst Park, Harsimus Cove and "
                 "Paulus Hook with the glass towers of Newport, Harborside and Exchange Place.",
        "transit": "Four PATH stations: Newport and Grove Street (trains to Midtown 33rd St and to World Trade Center), "
                   "Exchange Place (World Trade Center only), and Hoboken just north. Hudson-Bergen Light Rail runs "
                   "along the waterfront.",
        "crime": "Violent crime per resident is below the city average. Property crime is above it, driven by "
                 "theft and shoplifting around busy retail and transit hubs such as Newport Centre and Grove Street.",
    },
    "Heights": {
        "intro": "The Heights sits on the Palisades cliff in the north of the city, a largely residential area of "
                 "rowhouses and small multi-family homes around Riverview-Fisk Park, Pershing Field and the Reservoir.",
        "transit": "No PATH station inside the area; Journal Square and Hoboken PATH are a walk or short bus ride "
                   "away, and the 9th Street-Congress Street light rail station connects to Hoboken.",
        "crime": "The lowest violent-crime rate of the six areas, at under half the city average, and the lowest "
                 "property-crime rate too.",
    },
    "Journal Square": {
        "intro": "The city's civic and transit centre around the Journal Square Transportation Center, with India "
                 "Square's shops on Newark Avenue and a wave of new residential towers.",
        "transit": "Journal Square PATH (trains to Midtown 33rd St and World Trade Center) and a major bus terminal.",
        "crime": "Per-resident rates look high mainly because the area is small and commercial: many visitors and "
                 "few residents. Most incidents are theft. Rates per resident overstate the risk for people who live here.",
    },
    "West Side": {
        "intro": "A residential area west of Journal Square, including Marion, Lincoln Park and the West Side Avenue "
                 "corridor near New Jersey City University and the Hackensack River.",
        "transit": "No PATH station; Journal Square PATH is a bus ride away, and West Side Avenue light rail runs to "
                   "Bayonne and Hoboken.",
        "crime": "Violent and property crime per resident are both below the city average.",
    },
    "Bergen-Lafayette": {
        "intro": "A large, varied area between Downtown and Greenville. The city's official map puts McGinley Square's "
                 "Bergen Hill blocks, the Lafayette and Communipaw neighborhoods, and Liberty State Park all inside it. "
                 "New mid-rise buildings are concentrated near the Liberty State Park and Garfield Avenue light rail stations.",
        "transit": "No PATH station; Grove Street and Journal Square PATH are reachable by bus or a longer walk, and the "
                   "light rail runs along its eastern edge.",
        "crime": "The highest area-wide violent rate in the city, but it varies a lot block by block. Several of the "
                 "new buildings near Liberty State Park sit on some of the calmer blocks in the city, which is why "
                 "the dashboard scores each listing by its own surroundings instead of by area.",
    },
    "Greenville": {
        "intro": "The southernmost part of Jersey City, mostly residential, bordering Bayonne, with Port Liberte on the "
                 "waterfront and older housing stock inland.",
        "transit": "No PATH station; light rail stops at Danforth Avenue, Richard Street, Martin Luther King Drive and "
                   "West Side Avenue.",
        "crime": "Violent crime per resident is somewhat above the city average; property crime is below it.",
    },
}
TOWNS = {
    "Hoboken": "A separate city north of Downtown Jersey City: a dense, walkable grid of brownstones with its own PATH "
               "terminal (trains to Midtown 33rd St and World Trade Center) and an NJ Transit rail and ferry hub.",
    "Weehawken": "A small township north of Hoboken on the Palisades, with ferry service to Midtown and the Lincoln "
                 "Tunnel. No PATH station.",
    "Union City": "Densely populated city on the Palisades west of Weehawken, built around the Bergenline Avenue "
                  "shopping corridor. No PATH station; buses run to Manhattan.",
    "West New York": "Dense town north of Union City along the Palisades, with high-rises on the waterfront and the "
                     "Bergenline corridor inland. No PATH station; buses and ferries serve Manhattan.",
}

stats = M["area_stats"]
city_pop = sum(s["pop"] for s in stats.values())
city_v = sum(s["violent"] for s in stats.values())
city_p = sum(s["property"] for s in stats.values())
city_vr = city_v / city_pop * 1000
subs = collections.defaultdict(set)
for n in M["neighborhoods"]:
    subs[n["area"]].add(n["name"].replace("Palus Hook", "Paulus Hook").replace("Resorvior", "Reservoir"))
period = M["period"]
fbi = M["town_rates_2024"]


def heading(level, title, cls):
    return f'<h{level} class="{cls}" id="{slug(title)}"><a href="#{slug(title)}">{esc(title)}</a></h{level}>'


def area_section(name, d):
    s = stats[name]
    vr, pr = s["violent"] / s["pop"] * 1000, s["property"] / s["pop"] * 1000
    top = ", ".join(f"{esc(t.lower())} ({c})" for t, c in sorted(s["types"].items(), key=lambda x: -x[1])[:4])
    return f"""
    <section class="hood" aria-labelledby="{slug(name)}">
      {heading(2, name, "hood__title")}
      <p>{esc(d['intro'])}</p>
      <h3 class="hood__sub" id="{slug(name)}-neighborhoods"><a href="#{slug(name)}-neighborhoods">Neighborhoods</a></h3>
      <p>{esc(", ".join(sorted(subs[name])))}</p>
      <h3 class="hood__sub" id="{slug(name)}-transit"><a href="#{slug(name)}-transit">Getting to Manhattan</a></h3>
      <p>{esc(d['transit'])}</p>
      <h3 class="hood__sub" id="{slug(name)}-crime"><a href="#{slug(name)}-crime">Crime</a></h3>
      <p>{esc(d['crime'])}</p>
      <table class="stat-table">
        <thead><tr><th>{period['from'][:4]} so far</th><th class="num">Incidents</th><th class="num">Per 1,000 residents</th><th class="num">vs. city average</th></tr></thead>
        <tbody>
          <tr><td>Violent crime</td><td class="num">{s['violent']}</td><td class="num">{vr:.1f}</td><td class="num">{vr / city_vr:.2f}&times;</td></tr>
          <tr><td>Property crime</td><td class="num">{s['property']}</td><td class="num">{pr:.1f}</td><td class="num">{pr / (city_p / city_pop * 1000):.2f}&times;</td></tr>
        </tbody>
      </table>
      <p class="note">About {s['pop']:,} residents (2020 Census). Most common: {top}.</p>
    </section>"""


def town_section(name, text):
    r = fbi.get(name, {})
    jc = fbi["Jersey City"]
    note = f" ({esc(r['note'])})" if r.get("note") else ""
    return f"""
    <section class="hood" aria-labelledby="{slug(name)}">
      {heading(2, name, "hood__title")}
      <p>{esc(text)}</p>
      <h3 class="hood__sub" id="{slug(name)}-crime"><a href="#{slug(name)}-crime">Crime</a></h3>
      <table class="stat-table">
        <thead><tr><th>2024 (FBI)</th><th class="num">Offenses</th><th class="num">Per 100,000</th><th class="num">Jersey City</th></tr></thead>
        <tbody>
          <tr><td>Violent crime</td><td class="num">{r.get('violent', '–')}</td><td class="num">{r.get('violent_per_100k', 0):.0f}</td><td class="num">{jc['violent_per_100k']:.0f}</td></tr>
          <tr><td>Property crime</td><td class="num">{r.get('property', '–')}</td><td class="num">{r.get('property_per_100k', 0):.0f}</td><td class="num">{jc['property_per_100k']:.0f}</td></tr>
        </tbody>
      </table>
      <p class="note">Town-wide figures from the FBI Crime Data Explorer{note}. New Jersey overall: {fbi['New Jersey']['violent_per_100k']:.0f} violent per 100,000.</p>
    </section>"""


names = list(JC_AREAS) + list(TOWNS)
# Contents: every section; each region lists its subsections, shown only while that
# region is in view (CSS :target-current, see styles.css).
SUBS = {n: ["Neighborhoods", "Getting to Manhattan", "Crime"] for n in JC_AREAS} | {n: ["Crime"] for n in TOWNS}


def toc_item(n):
    sub = "".join(f'<li><a href="#{slug(n)}-{slug(x)}">{esc(x)}</a></li>' for x in SUBS.get(n, []))
    return (f'      <li class="toc__item"><a href="#{slug(n)}">{esc(n)}</a>'
            + (f'<ol class="toc__sub">{sub}</ol>' if sub else "") + "</li>")


toc = "\n".join(toc_item(n) for n in ["Jersey City overall"] + names + ["In the Dashboard", "Sources"])
th = M["thresholds"]
page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Neighborhoods · The Property Registry</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Playfair+Display:wght@700;900&amp;family=Source+Serif+4:opsz,wght@8..60,400;8..60,600&amp;display=swap" />
<link rel="stylesheet" href="/styles.css" />
</head>
<body data-page="article">
  <nav class="navbar" aria-label="Site">
    <a class="navbar__brand" href="/">The Property Registry</a>
    <a class="navbar__link" href="/map/">Map</a>
    <a class="navbar__link" href="/neighborhood/" aria-current="page">Neighborhoods</a>
  </nav>
  <div class="article-layout">
  <nav class="toc" aria-label="Contents">
    <p class="toc__title">Contents</p>
    <ol class="toc__list">
{toc}
    </ol>
  </nav>
  <main class="article">
    <header class="article__head">
      <p class="article__kicker">Jersey City &amp; Hudson County</p>
      <h1 class="article__title">The Neighborhoods</h1>
      <p class="article__lede">What each area is like, how it connects to Manhattan, and what official crime data says about it.
        Jersey City figures cover {period['from']} to {period['to']} from the Jersey City Police Department; other towns use FBI 2024 figures.</p>
    </header>
    <section class="hood" aria-labelledby="jersey-city-overall">
      {heading(2, "Jersey City overall", "hood__title")}
      <p>Across the city there were {city_v:,} violent and {city_p:,} property incidents in {period['from'][:4]} so far,
        about {city_vr:.1f} violent and {city_p / city_pop * 1000:.1f} property incidents per 1,000 residents. JCPD reports
        2026 crime down about 10% on the same period of 2025, with murders down from 9 to 7. Jersey City is divided into
        six official areas, each made up of smaller neighborhoods.</p>
    </section>
{''.join(area_section(n, d) for n, d in JC_AREAS.items())}
{''.join(town_section(n, t) for n, t in TOWNS.items())}
    <section class="hood" aria-labelledby="in-the-dashboard">
      {heading(2, "In the Dashboard", "hood__title")}
      <p>Area averages hide a lot: one area can contain both calm and busy blocks. So each Jersey City listing is
        scored on its own surroundings: the number of violent incidents within {M['radius_mi']} miles of it, compared with
        the same count at every residential census-tract point in the city.</p>
      <ul>
        <li>Below the {th['caution_pctile']}th percentile (fewer than {th['caution']} incidents nearby): no change to Match.</li>
        <li>{th['caution_pctile']}th to {th['avoid_pctile']}th percentile ({th['caution']}&ndash;{th['avoid'] - 1} incidents): Match &times; 0.9.</li>
        <li>{th['avoid_pctile']}th percentile and up ({th['avoid']}+ incidents): Match &times; 0.75.</li>
      </ul>
      <p>Listings in other towns use the town-wide FBI rate; all four nearby towns report lower violent crime per resident
        than Jersey City, so they are not discounted. Trust scores are never affected by location.</p>
    </section>
    <section class="hood" aria-labelledby="sources">
      {heading(2, "Sources", "hood__title")}
      <ul>
        <li>Jersey City Police Department, <a href="https://impact.jcnj.org" target="_blank" rel="noopener">JC IMPACT crime data portal</a> &mdash; incidents and CompStat reports (preliminary).</li>
        <li>City of Jersey City <a href="https://data.jerseycitynj.gov" target="_blank" rel="noopener">open data</a> &mdash; official neighborhood boundaries and 2020 census tracts.</li>
        <li>US Census Bureau <a href="https://tigerweb.geo.census.gov" target="_blank" rel="noopener">TIGERweb</a> &mdash; town boundaries.</li>
        <li>FBI <a href="https://cde.ucr.cjis.gov" target="_blank" rel="noopener">Crime Data Explorer</a> &mdash; 2024 offenses known to law enforcement, by town.</li>
      </ul>
      <p class="note">Population is assigned to an area by each census tract's centre point, so small areas are approximate.
        Data built {M['built_at']}.</p>
    </section>
  </main>
  </div>
</body>
</html>
"""
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(page, encoding="utf-8")
print(f"wrote {OUT.relative_to(ROOT)} ({len(names)} sections)")
