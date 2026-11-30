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

Model (strict, user 2026-11-29: "punish not-so-good neighbourhoods more"):
  Inside Jersey City a listing gets a weighted SCORE from the incidents around it:
  each incident counts by severity (WEIGHTS: gunfire and homicide far above an
  assault; burglary a little, since break-ins matter to a resident), full weight
  within RADIUS_MI and half weight out to OUTER_MI. That score is ranked against the
  same score at every census-tract interior point in the city (a proxy for "where
  people live"): below the 50th percentile is 'ok', 50th-80th is 'caution', 80th and
  up is 'avoid'. On top of that, any official area whose violent rate per resident is
  more than FLOOR_RATIO x the city average (Bergen-Lafayette, Greenville) is never
  better than 'caution'. Outside Jersey City the town's FBI violent rate is compared
  with Jersey City's.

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

RADIUS_MI, OUTER_MI = 0.25, 0.5
CAUTION_PCTILE, AVOID_PCTILE = 50, 80
FLOOR_RATIO = 1.25
VIOLENT = {"Homicide", "Rape", "Robbery", "Aggravated Assault", "Shooting Hit", "Shots Fired"}
WEIGHTS = {"Homicide": 5, "Shooting Hit": 4, "Shots Fired": 3, "Robbery": 2, "Rape": 2,
           "Aggravated Assault": 1, "Burglary": 0.25}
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


def score_near(lat, lng, pts):
    """Severity-weighted incidents: full weight within RADIUS_MI, half out to OUTER_MI."""
    s = 0.0
    for a, b, w in pts:
        if abs(a - lat) < 0.009 and abs(b - lng) < 0.012:
            d = miles(lat, lng, a, b)
            s += w if d <= RADIUS_MI else w / 2 if d <= OUTER_MI else 0
    return round(s, 2)


def main():
    incidents, through = impact_incidents()
    neighborhoods = get_json(JC_DATA.format("jersey-city-neighborhoods"))["features"]
    tracts = get_json(JC_DATA.format("census-tracts-2020"))["features"]
    towns = get_json(TIGER, where="STATE='34' AND COUNTY='017'", outFields="BASENAME", f="geojson", outSR=4326)["features"]

    nb = [{"area": f["properties"]["area"], "name": f["properties"]["neighborho"], "geometry": rnd(f["geometry"])}
          for f in neighborhoods]
    town_polys = [{"name": f["properties"]["BASENAME"], "geometry": rnd(f["geometry"])} for f in towns]

    weighted = [[round(x["lat"], 5), round(x["lng"], 5), WEIGHTS[x["type"]]] for x in incidents if x["type"] in WEIGHTS]
    ref = sorted(score_near(float(t["properties"]["intptlat_1"]), float(t["properties"]["intptlon_1"]), weighted)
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

    # per official neighborhood (53): incident mix + resident points by strict tier
    def nb_of(lng, lat):
        return next((n for n in nb if in_geom(lng, lat, n["geometry"])), None)
    nstats = {}
    for x in incidents:
        n = nb_of(x["lng"], x["lat"])
        if n:
            d = nstats.setdefault(n["name"], {"area": n["area"], "violent": 0, "gun": 0, "property": 0, "score": 0.0})
            d["violent"] += x["type"] in VIOLENT
            d["gun"] += x["type"] in ("Homicide", "Shooting Hit", "Shots Fired")
            d["property"] += x["type"] in PROPERTY
            d["score"] = round(d["score"] + WEIGHTS.get(x["type"], 0), 2)
    for t in tracts:
        p = t["properties"]
        lat, lng = float(p["intptlat_1"]), float(p["intptlon_1"])
        n = nb_of(lng, lat)
        if n:
            d = nstats.setdefault(n["name"], {"area": n["area"], "violent": 0, "gun": 0, "property": 0, "score": 0.0})
            d["pop"] = d.get("pop", 0) + int(float(p["total_popu"] or 0))
            d.setdefault("tract_scores", []).append(score_near(lat, lng, weighted))
    for a in stats:
        stats[a]["gun"] = sum(stats[a]["types"].get(k, 0) for k in ("Homicide", "Shooting Hit", "Shots Fired"))

    city_rate = sum(s["violent"] for s in stats.values()) / sum(s["pop"] for s in stats.values()) * 1e5
    floor = sorted(a for a, s in stats.items() if s["pop"] and s["violent"] / s["pop"] * 1e5 > FLOOR_RATIO * city_rate)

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
        "radius_mi": RADIUS_MI, "outer_mi": OUTER_MI, "weights": WEIGHTS,
        "thresholds": {"caution": pct(CAUTION_PCTILE), "avoid": pct(AVOID_PCTILE),
                       "caution_pctile": CAUTION_PCTILE, "avoid_pctile": AVOID_PCTILE},
        "caution_floor_areas": floor, "floor_ratio": FLOOR_RATIO, "city_violent_per_100k": round(city_rate, 1),
        "reference_scores": ref,
        "weighted_points": weighted,
        "area_stats": stats,
        "neighborhood_stats": nstats,
        "town_rates_2024": TOWN_RATES_2024,
        "neighborhoods": nb,
        "towns": town_polys,
    }
    OUT.write_text(json.dumps(model, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB): {len(incidents)} incidents "
          f"({len(weighted)} weighted) {model['period']['from']}..{model['period']['to']}; "
          f"thresholds caution>={model['thresholds']['caution']} avoid>={model['thresholds']['avoid']} "
          f"(score within {RADIUS_MI}/{OUTER_MI} mi); caution floor: {floor}")


if __name__ == "__main__":
    main()
