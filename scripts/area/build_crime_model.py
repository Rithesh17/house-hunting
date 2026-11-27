#!/usr/bin/env python3
import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
"""Build the official-data crime model for the Jersey City region profile.

Writes regions/jersey_city_crime.json, which scripts/lib/geo.py uses to classify each
listing's area tier ('ok' / 'caution' / 'avoid') and its neighborhood name.

Every input is an official public source:
  * JCPD IMPACT portal (https://impact.jcnj.org) - 2026 year-to-date incidents,
    geocoded to block level by the Jersey City Police Department.
  * Jersey City open data (data.jerseycitynj.gov) - official neighborhood polygons
    (53 neighborhoods grouped into 6 areas) and 2020 census tracts with population.
  * US Census TIGERweb - Hudson County municipal boundaries (Hoboken, Weehawken,
    Union City, West New York, ...).
  * FBI Crime Data Explorer, 2024 "Offenses Known to Law Enforcement" (Table 8) -
    town-level rates for the towns outside Jersey City (static table below).

Model (deliberately mild):
  Inside Jersey City a listing is scored by the number of VIOLENT incidents within
  RADIUS_MI of it, ranked against the same count at every census-tract interior
  point in the city (a proxy for "where people live"). Below the 75th percentile is
  'ok', 75th-90th is 'caution', 90th and up is 'avoid'. Outside Jersey City the
  town's FBI violent rate is compared with Jersey City's.

Usage:  py scripts/area/build_crime_model.py
"""
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "regions" / "jersey_city_crime.json"
UA = {"User-Agent": "house-hunting-dashboard/1.0 (personal research)"}

RADIUS_MI = 0.25
CAUTION_PCTILE, AVOID_PCTILE = 75, 90
VIOLENT = {"Homicide", "Rape", "Robbery", "Aggravated Assault", "Shooting Hit", "Shots Fired"}
PROPERTY = {"Burglary", "Theft", "Theft from Auto", "Stolen Vehicle", "Shoplifting"}

# FBI Crime Data Explorer, 2024, Table 8 (offenses known to law enforcement). Rates
# per 100,000 residents. Union City began NIBRS mid-2024, so its year is partial.
TOWN_RATES_2024 = {
    "Jersey City":   {"violent": 1673, "property": 6045, "violent_per_100k": 561.6, "property_per_100k": 2029.1},
    "Hoboken":       {"violent": 108,  "property": 1022, "violent_per_100k": 188.5, "property_per_100k": 1783.8},
    "Union City":    {"violent": 202,  "property": 1083, "violent_per_100k": 314.4, "property_per_100k": 1685.4,
                      "note": "partial-year NIBRS reporting in 2024"},
    "West New York": {"violent": 152,  "property": 750,  "violent_per_100k": 296.5, "property_per_100k": 1463.0},
    "Weehawken":     {"violent": 28,   "property": 251,  "violent_per_100k": 158.9, "property_per_100k": 1425.0},
    "New Jersey":    {"violent_per_100k": 218.0, "property_per_100k": 1427.0},
}

JC_DATA = "https://data.jerseycitynj.gov/api/explore/v2.1/catalog/datasets/{}/exports/geojson"
TIGER = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
         "Places_CouSub_ConCity_SubMCD/MapServer/1/query")


def get_json(url, **params):
    r = requests.get(url, params=params or None, headers=UA, timeout=120)
    r.raise_for_status()
    return r.json()


def impact_incidents() -> tuple[list, str]:
    """The IMPACT portal bundles its incident list into one of its page scripts."""
    html = requests.get("https://impact.jcnj.org/", headers=UA, timeout=60).text
    through = (re.search(r'"through":"(\d{4}-\d{2}-\d{2})"', html.replace('\\"', '"')) or [None, ""])[1]
    for src in sorted(set(re.findall(r'src="(/_next/static/[^"]+\.js)"', html))):
        js = requests.get("https://impact.jcnj.org" + src, headers=UA, timeout=120).text
        i = js.find('"incidents":[')
        if i >= 0:
            data, _ = json.JSONDecoder().raw_decode(js[i + len('"incidents":'):])
            return data, through
    sys.exit("IMPACT incident list not found - the portal layout may have changed.")


def rnd(geom, nd=5):
    def r(c):
        return [round(c[0], nd), round(c[1], nd)] if isinstance(c[0], (int, float)) else [r(x) for x in c]
    return {"type": geom["type"], "coordinates": r(geom["coordinates"])}


def in_ring(x, y, ring):
    c, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]; xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi:
            c = not c
        j = i
    return c


def in_geom(lng, lat, geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return any(in_ring(lng, lat, p[0]) and not any(in_ring(lng, lat, h) for h in p[1:]) for p in polys)


def miles(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * 3958.8 * math.asin(math.sqrt(h))


def count_near(lat, lng, pts):
    return sum(1 for a, b in pts if abs(a - lat) < 0.005 and abs(b - lng) < 0.007 and miles(lat, lng, a, b) <= RADIUS_MI)


def main():
    incidents, through = impact_incidents()
    neighborhoods = get_json(JC_DATA.format("jersey-city-neighborhoods"))["features"]
    tracts = get_json(JC_DATA.format("census-tracts-2020"))["features"]
    towns = get_json(TIGER, where="STATE='34' AND COUNTY='017'", outFields="BASENAME", f="geojson", outSR=4326)["features"]

    nb = [{"area": f["properties"]["area"], "name": f["properties"]["neighborho"], "geometry": rnd(f["geometry"])}
          for f in neighborhoods]
    town_polys = [{"name": f["properties"]["BASENAME"], "geometry": rnd(f["geometry"])} for f in towns]

    violent = [[round(x["lat"], 5), round(x["lng"], 5)] for x in incidents if x["type"] in VIOLENT]
    ref = sorted(count_near(float(t["properties"]["intptlat_1"]), float(t["properties"]["intptlon_1"]), violent)
                 for t in tracts)
    pct = lambda p: ref[min(len(ref) - 1, int(p / 100 * len(ref)))]

    # per-area stats (for the neighborhood article): incidents and 2020 population
    def area_of(lng, lat):
        return next((n["area"] for n in nb if in_geom(lng, lat, n["geometry"])), None)
    stats = {}
    for t in tracts:
        p = t["properties"]
        a = area_of(float(p["intptlon_1"]), float(p["intptlat_1"]))
        if a:
            stats.setdefault(a, {"pop": 0, "violent": 0, "property": 0, "types": {}})["pop"] += int(float(p["total_popu"] or 0))
    for x in incidents:
        a = area_of(x["lng"], x["lat"])
        if not a or a not in stats:
            continue
        s = stats[a]
        s["types"][x["type"]] = s["types"].get(x["type"], 0) + 1
        if x["type"] in VIOLENT:
            s["violent"] += 1
        elif x["type"] in PROPERTY:
            s["property"] += 1

    model = {
        "built_at": dt.date.today().isoformat(),
        "period": {"from": min(x["date"] for x in incidents), "to": max(x["date"] for x in incidents),
                   "portal_through": through},
        "sources": {
            "incidents": "Jersey City Police Department, JC IMPACT portal - https://impact.jcnj.org",
            "neighborhoods": "City of Jersey City open data - jersey-city-neighborhoods",
            "population": "City of Jersey City open data - census-tracts-2020 (2020 Census)",
            "towns": "US Census TIGERweb - Hudson County subdivisions",
            "town_rates": "FBI Crime Data Explorer 2024, Table 8 (offenses known to law enforcement)",
        },
        "radius_mi": RADIUS_MI,
        "thresholds": {"caution": pct(CAUTION_PCTILE), "avoid": pct(AVOID_PCTILE),
                       "caution_pctile": CAUTION_PCTILE, "avoid_pctile": AVOID_PCTILE},
        "reference_counts": ref,
        "violent_points": violent,
        "area_stats": stats,
        "town_rates_2024": TOWN_RATES_2024,
        "neighborhoods": nb,
        "towns": town_polys,
    }
    OUT.write_text(json.dumps(model, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB): {len(incidents)} incidents "
          f"({len(violent)} violent) {model['period']['from']}..{model['period']['to']}; "
          f"thresholds caution>={model['thresholds']['caution']} avoid>={model['thresholds']['avoid']} "
          f"violent within {RADIUS_MI} mi")


if __name__ == "__main__":
    main()
