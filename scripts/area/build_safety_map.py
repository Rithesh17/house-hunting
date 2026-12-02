#!/usr/bin/env python3
import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
"""Build the area-safety map (user 2026-12-02): 4-step consensus rating (ok / mostly /
caution / avoid) at Census block-group granularity.

  * Jersey City: every TIGER block group starts with the consensus tier of the official
    neighborhood it mostly lies in (regions/jersey_city_safety.yaml `regions`), then can only
    go DOWN via named `pockets` (e.g. the Tonnelle Ave motel strip) or a gunfire cluster in
    the JCPD incidents (`hotspots`; never a single report, never robbery/assault counts).
    Adjacent block groups with the same neighborhood, tier and reason are merged.
  * Hoboken / Weehawken / Union City / West New York: rated whole (`towns`).
Every shape is clipped to land with TIGER areal hydrography.

Writes regions/jersey_city_safety_areas.json (what scripts/lib/geo.py classifies against)
and dashboard/safety-areas.geojson (the map: regions + one outline per tier).
    py scripts/area/build_safety_map.py      # then sync_supabase.py + deploy the dashboard
"""
import json
from pathlib import Path

import requests
import yaml
from shapely.geometry import LineString, Point, mapping, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "regions" / "jersey_city_crime.json"
RATINGS = ROOT / "regions" / "jersey_city_safety.yaml"
AREAS = ROOT / "regions" / "jersey_city_safety_areas.json"
OUT = ROOT / "dashboard" / "safety-areas.geojson"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb"
UA = {"User-Agent": "house-hunting-dashboard/1.0 (personal research)"}
ORDER = ["ok", "mostly", "caution", "avoid"]          # best -> worst
LABEL = {"ok": "Safe", "mostly": "Mostly safe", "caution": "Caution", "avoid": "Avoid"}
M_PER_DEG = 111_000 * 0.76                              # rough metres per degree at 40.7 N (lng)


def worse(a, b):
    return a if ORDER.index(a) >= ORDER.index(b) else b


def step_down(t):
    return ORDER[min(ORDER.index(t) + 1, len(ORDER) - 1)]


def tiger(path, **params):
    p = dict(returnGeometry="true", outSR=4326, f="geojson") | params
    return requests.get(f"{TIGER}/{path}/query", params=p, headers=UA, timeout=180).json()["features"]


def water(bounds):
    x0, y0, x1, y1 = bounds
    feats = tiger("Hydro/MapServer/1", geometry=f"{x0},{y0},{x1},{y1}", geometryType="esriGeometryEnvelope",
                  inSR=4326, spatialRel="esriSpatialRelIntersects", outFields="NAME")
    return unary_union([shape(f["geometry"]).buffer(0) for f in feats])


def to_geojson(g):
    def r(c):
        return [round(c[0], 5), round(c[1], 5)] if isinstance(c[0], (int, float)) else [r(x) for x in c]
    m = mapping(g.simplify(0.00002, preserve_topology=True))
    return {"type": m["type"], "coordinates": r(json.loads(json.dumps(m["coordinates"])))}


def land(g, wet):
    g = g.buffer(0).difference(wet)
    return unary_union([q for q in getattr(g, "geoms", [g]) if q.area > 2e-7])   # drop river slivers


def main():
    model = json.loads(MODEL.read_text(encoding="utf-8"))
    rat = yaml.safe_load(RATINGS.read_text(encoding="utf-8"))
    regions, towns = rat.get("regions") or {}, rat.get("towns") or {}
    hs, pockets = rat.get("hotspots") or {}, rat.get("pockets") or []
    hoods = [(f"{n['area']} / {n['name']}", shape(n["geometry"]).buffer(0)) for n in model["neighborhoods"]]
    missing = [k for k, _ in hoods if k not in regions]
    if missing:
        raise SystemExit(f"unrated Jersey City neighborhoods (add them to {RATINGS.name}): {missing}")
    jc = shape(next(t for t in model["towns"] if t["name"] == "Jersey City")["geometry"]).buffer(0)
    wet = water(jc.union(unary_union([shape(t["geometry"]) for t in model["towns"] if t["name"] in towns])).bounds)

    # gunfire points from the JCPD model: weight 5 homicide, 4 shooting hit, 3 shots fired
    guns = [(Point(b, a), w) for a, b, w in model["weighted_points"] if w in (3, 4, 5)]
    edge = (hs.get("edge_m", 40)) / M_PER_DEG
    pocket_geoms = [(p, LineString(p["line"]).buffer(p.get("within_m", 120) / M_PER_DEG)) for p in pockets]

    bgs = tiger("Tracts_Blocks/MapServer/11", where="STATE='34' AND COUNTY='017'", outFields="GEOID")
    groups = {}   # (hood, tier, reason) -> [geoms]
    counts = {t: 0 for t in ORDER}
    for f in bgs:
        g = shape(f["geometry"]).buffer(0)
        if not g.representative_point().within(jc):
            continue
        g = g.intersection(jc)
        hood = max(hoods, key=lambda h: h[1].intersection(g).area)[0]
        base = regions[hood]["tier"]
        tier, reason = base, ""
        for p, zone in pocket_geoms:
            if g.area and g.intersection(zone).area / g.area >= p.get("min_share", 0.3) and worse(p["tier"], tier) != tier:
                tier, reason = worse(p["tier"], tier), p["note"]
        gb = g.buffer(edge)
        hit = [w for pt, w in guns if gb.contains(pt)]
        n, shot = len(hit), sum(w in (4, 5) for w in hit)
        av, sd = hs.get("avoid") or {}, hs.get("step_down") or {}
        why = (f"{n} gunfire incidents here in {model['period']['to'][:4]}, {shot} with someone shot (JCPD), "
               f"so this part is rated")
        if av and n >= av["gunfire_min"] and shot >= av["shot_min"] and tier != "avoid":
            tier, reason = "avoid", f"{why} {LABEL['avoid']}."
        elif sd and n >= sd["gunfire_min"] and shot >= sd["shot_min"] and tier == base and tier != "avoid":
            tier = step_down(tier)
            reason = f"{why} {LABEL[tier]}."
        counts[tier] += 1
        groups.setdefault((hood, tier, reason), []).append(g)

    feats = []
    for (hood, tier, reason), gs in groups.items():
        g = land(unary_union([x.buffer(0.00001) for x in gs]).buffer(-0.00001), wet)
        if g.is_empty:
            continue
        note = regions[hood]["note"] + (f" {reason}" if reason else "")
        feats.append({"type": "Feature", "geometry": to_geojson(g),
                      "properties": {"kind": "region", "name": hood.split(" / ", 1)[1], "area": hood.split(" / ", 1)[0],
                                     "tier": tier, "base": regions[hood]["tier"], "note": note}})
    for t in model["towns"]:
        r = towns.get(t["name"])
        if r:
            feats.append({"type": "Feature", "geometry": to_geojson(land(shape(t["geometry"]), wet)),
                          "properties": {"kind": "region", "name": t["name"], "area": t["name"], "town": True,
                                         "tier": r["tier"], "base": r["tier"], "note": r["note"]}})
    AREAS.write_text(json.dumps({"built_from": "TIGER block groups + regions/jersey_city_safety.yaml + JCPD gunfire",
                                 "period": model["period"], "features": feats}, separators=(",", ":")), encoding="utf-8")
    # map: the regions plus one dissolved outline per tier (strong border only where the tier changes)
    out = list(feats)
    for tier in ORDER:
        same = [shape(f["geometry"]).buffer(0.00003) for f in feats if f["properties"]["tier"] == tier]
        if same:
            g = land(unary_union(same).buffer(-0.00003), wet)
            out.append({"type": "Feature", "geometry": to_geojson(g), "properties": {"kind": "tier", "tier": tier}})
    OUT.write_text(json.dumps({"type": "FeatureCollection", "features": out}, separators=(",", ":")), encoding="utf-8")
    print(f"JC block groups by tier: {counts}")
    print(f"{AREAS.relative_to(ROOT)} + {OUT.relative_to(ROOT)}: {len(feats)} regions, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
