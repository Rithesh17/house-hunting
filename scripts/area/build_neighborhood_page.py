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
        "crime": "The busiest commercial hub in the city. Most incidents are theft, but robbery and assault cluster "
                 "around the transit centre and Kennedy Boulevard, so blocks right next to the square score Caution "
                 "under the dashboard's rules. Side streets toward the Heights and St. Joseph's are calmer.",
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
        "crime": "The highest violent-crime rate in the city, close to double the city average per resident, and the "
                 "most gunfire. It is concentrated in Jackson Hill and along Martin Luther King Drive, Ocean Avenue and "
                 "lower Bergen Avenue. The new buildings near Liberty State Park sit on calmer blocks, but the dashboard "
                 "never rates any part of this area better than Caution.",
    },
    "Greenville": {
        "intro": "The southernmost part of Jersey City, mostly residential, bordering Bayonne, with Port Liberte on the "
                 "waterfront and older housing stock inland.",
        "transit": "No PATH station; light rail stops at Danforth Avenue, Richard Street, Martin Luther King Drive and "
                   "West Side Avenue.",
        "crime": "Violent crime per resident is well above the city average (more than 1.25 times), with most of it "
                 "in South Greenville, State College and around Our Lady of Mercy. Port Liberte and Society Hill are "
                 "quiet gated enclaves. The dashboard never rates any part of this area better than Caution.",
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
city_rob = sum(s["types"].get("Robbery", 0) for s in stats.values())
city_gun = sum(s.get("gun", 0) for s in stats.values())
subs = collections.defaultdict(set)
for n in M["neighborhoods"]:
    subs[n["area"]].add(n["name"].replace("Palus Hook", "Paulus Hook").replace("Resorvior", "Reservoir"))
period = M["period"]
fbi = M["town_rates_2024"]
th = M["thresholds"]
FLOOR = set(M.get("caution_floor_areas", []))
FACT = {"ok": 1.0, "caution": 0.7, "avoid": 0.35}
nstats = M.get("neighborhood_stats", {})
LABEL = {"ok": "OK", "caution": "Caution", "avoid": "Avoid"}


def tier_of(score, area):
    t = "avoid" if score >= th["avoid"] else "caution" if score >= th["caution"] else "ok"
    return "caution" if t == "ok" and area in FLOOR else t


def chip(t):
    return f'<span class="tier tier--{t}">{LABEL[t]}</span>'


def area_mix(area):
    """Share of the area's residents (census-tract points, weighted by population) per tier."""
    tot = {"ok": 0, "caution": 0, "avoid": 0}
    for n in nstats.values():
        if n["area"] != area or not n.get("tract_scores"):
            continue
        per = (n.get("pop") or 0) / len(n["tract_scores"])
        for sc in n["tract_scores"]:
            tot[tier_of(sc, area)] += per
    total = sum(tot.values()) or 1
    return {k: round(v / total * 100) for k, v in tot.items()}


def nb_table(area):
    rows = []
    for name, n in sorted(nstats.items(), key=lambda x: -x[1]["score"]):
        if n["area"] != area:
            continue
        ts = sorted(n.get("tract_scores") or [])
        typical = chip(tier_of(ts[len(ts) // 2], area)) if ts else '<span class="note">few residents</span>'
        nm = name.replace("Palus Hook", "Paulus Hook").replace("Resorvior", "Reservoir")
        rows.append(f'<tr><td>{esc(nm)}</td><td class="num">{n["violent"]}</td><td class="num">{n["gun"]}</td>'
                    f'<td class="num">{n["property"]}</td><td>{typical}</td></tr>')
    return ('<div class="table-scroll"><table class="stat-table"><thead><tr><th>Neighborhood</th><th class="num">Violent</th>'
            '<th class="num">Gunfire</th><th class="num">Property</th><th>Typical rating</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table></div>")


def heading(level, title, cls):
    return f'<h{level} class="{cls}" id="{slug(title)}"><a href="#{slug(title)}">{esc(title)}</a></h{level}>'


def area_section(name, d):
    s = stats[name]
    vr, pr = s["violent"] / s["pop"] * 1000, s["property"] / s["pop"] * 1000
    top = ", ".join(f"{esc(t.lower())} ({c})" for t, c in sorted(s["types"].items(), key=lambda x: -x[1])[:4])
    mix = area_mix(name)
    gun = s.get("gun", 0)
    rob = s["types"].get("Robbery", 0)
    floor = (" Because its violent rate per resident is more than 1.25 times the city's, no listing here is rated "
             "better than Caution.") if name in FLOOR else ""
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
          <tr><td>&nbsp;&nbsp;of which robbery</td><td class="num">{rob}</td><td class="num">{rob / s['pop'] * 1000:.1f}</td><td class="num">{(rob / s['pop']) / (city_rob / city_pop):.2f}&times;</td></tr>
          <tr><td>Gunfire (homicide, shooting, shots fired)</td><td class="num">{gun}</td><td class="num">{gun / s['pop'] * 1000:.2f}</td><td class="num">{(gun / s['pop']) / (city_gun / city_pop):.2f}&times;</td></tr>
          <tr><td>Property crime</td><td class="num">{s['property']}</td><td class="num">{pr:.1f}</td><td class="num">{pr / (city_p / city_pop * 1000):.2f}&times;</td></tr>
        </tbody>
      </table>
      <p class="note">About {s['pop']:,} residents (2020 Census). Most common: {top}.</p>
      <h3 class="hood__sub" id="{slug(name)}-dashboard-rating"><a href="#{slug(name)}-dashboard-rating">Dashboard rating</a></h3>
      <p>Share of residents living on blocks the dashboard rates {chip('ok')} {mix['ok']}%,
        {chip('caution')} {mix['caution']}%, {chip('avoid')} {mix['avoid']}%.{floor}</p>
      {nb_table(name)}
      <p class="note">Incidents inside each official neighborhood's boundary, {period['from'][:4]} so far. The typical rating is
        that of the neighborhood's median census-tract point.</p>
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
SUBS = {n: ["Neighborhoods", "Getting to Manhattan", "Crime", "Dashboard rating"] for n in JC_AREAS} | {n: ["Crime"] for n in TOWNS}


def toc_item(n):
    sub = "".join(f'<li><a href="#{slug(n)}-{slug(x)}">{esc(x)}</a></li>' for x in SUBS.get(n, []))
    return (f'      <li class="toc__item"><a href="#{slug(n)}">{esc(n)}</a>'
            + (f'<ol class="toc__sub">{sub}</ol>' if sub else "") + "</li>")


toc = "\n".join(toc_item(n) for n in ["Jersey City overall", "At a glance", "Trends and caveats"] + names
                + ["In the Dashboard", "Sources"])


def glance_row(name):
    s = stats[name]
    mix = area_mix(name)
    vr = s["violent"] / s["pop"] * 1000
    overall = "avoid" if mix["avoid"] >= 25 else "caution" if mix["ok"] < 50 else "ok"
    return (f'<tr><td><a href="#{slug(name)}">{esc(name)}</a></td><td class="num">{vr:.1f}</td>'
            f'<td class="num">{vr / city_vr:.2f}&times;</td><td class="num">{s.get("gun", 0)}</td>'
            f'<td class="num">{mix["ok"]}%</td><td class="num">{mix["caution"]}%</td><td class="num">{mix["avoid"]}%</td>'
            f'<td>{chip(overall)}</td></tr>')


glance = "".join(glance_row(n) for n in sorted(JC_AREAS, key=lambda n: stats[n]["violent"] / stats[n]["pop"]))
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
        about {city_vr:.1f} violent and {city_p / city_pop * 1000:.1f} property incidents per 1,000 residents, including
        {city_gun} homicides, shootings and shots-fired reports. Jersey City is divided into
        six official areas, each made up of smaller neighborhoods.</p>
    </section>
    <section class="hood" aria-labelledby="at-a-glance">
      {heading(2, "At a glance", "hood__title")}
      <p>Areas ordered from lowest to highest violent crime per resident. The OK / Caution / Avoid columns show the share of
        residents living on blocks the dashboard gives each rating (see <a href="#in-the-dashboard">In the Dashboard</a>).</p>
      <div class="table-scroll"><table class="stat-table">
        <thead><tr><th>Area</th><th class="num">Violent / 1,000</th><th class="num">vs. city</th><th class="num">Gunfire</th>
          <th class="num">OK</th><th class="num">Caution</th><th class="num">Avoid</th><th>Overall</th></tr></thead>
        <tbody>{glance}</tbody>
      </table></div>
      <p>Hoboken and Weehawken report far less violent crime per resident than Jersey City (FBI 2024: {fbi['Hoboken']['violent_per_100k']:.0f}
        and {fbi['Weehawken']['violent_per_100k']:.0f} per 100,000, against {fbi['Jersey City']['violent_per_100k']:.0f}) and are rated OK throughout.</p>
      <p>Independent rankings agree on which areas are at the bottom. AreaVibes, NeighborhoodScout and HomeSnacks all place Greenville and
        Bergen-Lafayette as the city's highest-crime areas, with the West Side and the McGinley Square / Journal Square corridor next.
        Those sites estimate neighborhood figures from city-wide FBI totals, so the dashboard uses JCPD's own block-level incidents instead.</p>
    </section>
    <section class="hood" aria-labelledby="trends-and-caveats">
      {heading(2, "Trends and caveats", "hood__title")}
      <ul>
        <li><strong>Crime is falling.</strong> JCPD reports overall crime down about 25% for 2026 through November 14, compared with the same
          period of 2025. Homicides fell from 11 to 9, shooting victims from 29 to 25, shots-fired incidents from 47 to 28, robberies
          from 320 to 274 and thefts from 2,242 to 1,926.</li>
        <li><strong>Statewide gun violence is at a record low.</strong> New Jersey recorded 559 shooting victims in 2025, 28% fewer than in
          2024. It was the third record low in a row.</li>
        <li><strong>Older Jersey City figures are unreliable.</strong> A June 2026 audit found at least 3,251 criminal cases from 2021 to 2024
          that were never properly entered into the national reporting system. The city says pre-2025 figures should not be used as a
          benchmark, so the FBI 2024 rate for Jersey City is probably an undercount. This page relies on the 2026 incident data.</li>
        <li><strong>The 2026 figures are preliminary.</strong> The IMPACT portal marks all figures as subject to revision, and its totals
          can trail the department's press releases by a few weeks.</li>
        <li><strong>Busy places record more incidents.</strong> Shopping streets and transit hubs such as Newport Centre, Grove Street and
          Journal Square log many thefts and some assaults because of the crowds, not only because of the people who live there. The
          dashboard weights violent crime far above theft for this reason, but blocks right next to a hub still score higher than
          quiet side streets.</li>
      </ul>
    </section>
{''.join(area_section(n, d) for n, d in JC_AREAS.items())}
{''.join(town_section(n, t) for n, t in TOWNS.items())}
    <section class="hood" aria-labelledby="in-the-dashboard">
      {heading(2, "In the Dashboard", "hood__title")}
      <p>Area averages hide a lot: one area can contain both calm and busy blocks. So each Jersey City listing is
        scored on its own surroundings. Every {period['from'][:4]} incident around it counts by how serious it is:</p>
      <div class="table-scroll"><table class="stat-table">
        <thead><tr><th>Incident</th><th class="num">Weight</th></tr></thead>
        <tbody>{''.join(f'<tr><td>{esc(k)}</td><td class="num">{v:g}</td></tr>' for k, v in M['weights'].items())}</tbody>
      </table></div>
      <p>Incidents within {M['radius_mi']} miles count fully and those out to {M['outer_mi']} miles count half. The total is compared with
        the same score at every residential census-tract point in the city:</p>
      <ul>
        <li>{chip('ok')} Below the city median ({th['caution_pctile']}th percentile, a score under {th['caution']:g}): no change to Match.</li>
        <li>{chip('caution')} {th['caution_pctile']}th to {th['avoid_pctile']}th percentile (a score of {th['caution']:g} to {th['avoid']:g}): Match &times; {FACT['caution']}, and the listing ranks below every OK one.</li>
        <li>{chip('avoid')} {th['avoid_pctile']}th percentile and up (a score of {th['avoid']:g} or more): Match &times; {FACT['avoid']}, and the listing is taken off the dashboard.</li>
        <li>A listing in {' or '.join(sorted(FLOOR))}, where violent crime per resident is more than {M['floor_ratio']:g} times the city average, is rated Caution at best.</li>
      </ul>
      <p>Listings in other towns use the town-wide FBI rate, and a town with a higher rate than Jersey City's is rated Caution. Hoboken and
        Weehawken are both lower and are not discounted. Trust scores are never affected by location.</p>
    </section>
    <section class="hood" aria-labelledby="sources">
      {heading(2, "Sources", "hood__title")}
      <ul>
        <li>Jersey City Police Department, <a href="https://impact.jcnj.org" target="_blank" rel="noopener">JC IMPACT crime data portal</a> &mdash; incidents and CompStat reports (preliminary).</li>
        <li>City of Jersey City <a href="https://data.jerseycitynj.gov" target="_blank" rel="noopener">open data</a> &mdash; official neighborhood boundaries and 2020 census tracts.</li>
        <li>US Census Bureau <a href="https://tigerweb.geo.census.gov" target="_blank" rel="noopener">TIGERweb</a> &mdash; town boundaries.</li>
        <li>FBI <a href="https://cde.ucr.cjis.gov" target="_blank" rel="noopener">Crime Data Explorer</a> &mdash; 2024 offenses known to law enforcement, by town.</li>
        <li>Patch, <a href="https://patch.com/new-jersey/jersey-city/jersey-city-crime-statistics-drop-25-percent-city-says" target="_blank" rel="noopener">Jersey City Crime Statistics Drop 25 Percent, City Says</a>, and Hudson County View, <a href="https://hudsoncountyview.com/jersey-city-crime-data-shows-nearly-25-average-decline-officials-say/" target="_blank" rel="noopener">Jersey City crime data shows nearly 25% average decline</a> (November 2026).</li>
        <li>City of Jersey City, <a href="https://jerseycity.hosted.civiclive.com/news/findings_of_j_c_p_d_crime_data_audit" target="_blank" rel="noopener">findings of the JCPD crime data audit</a> (June 9, 2026) and <a href="https://jerseycity.hosted.civiclive.com/news/solomon___public_safety_launch_crime_data_portal" target="_blank" rel="noopener">launch of the crime data portal</a> (June 11, 2026).</li>
        <li>New Jersey Monitor, <a href="https://newjerseymonitor.com/2026/01/06/shootings-record-low-new-jersey/" target="_blank" rel="noopener">shootings hit a record low in New Jersey</a> (January 2026).</li>
        <li>Third-party neighborhood rankings (modelled estimates, for comparison only): <a href="https://www.areavibes.com/jersey+city-nj/crime" target="_blank" rel="noopener">AreaVibes</a>, <a href="https://www.neighborhoodscout.com/nj/jersey-city/greenville" target="_blank" rel="noopener">NeighborhoodScout</a>, <a href="https://www.homesnacks.com/worst-neighborhoods-in-jersey-city-nj/" target="_blank" rel="noopener">HomeSnacks</a>.</li>
      </ul>
      <p class="note">Population is assigned to an area by each census tract's centre point, so small areas are approximate.
        Data built {M['built_at']}.</p>
    </section>
  </main>
  </div>
  <script src="/config.js"></script>
  <script src="/search.js"></script>
</body>
</html>
"""
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(page, encoding="utf-8")
print(f"wrote {OUT.relative_to(ROOT)} ({len(names)} sections)")
