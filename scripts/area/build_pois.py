#!/usr/bin/env python3
import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
"""Build the nearby-amenities file for the active region profile.

ONE OpenStreetMap Overpass query over the region's bounds box (plus a 10-minute-walk
margin, so units near the edge still see places just outside it) fetches every named
grocery store, gym, coffee shop, restaurant and laundromat. scripts/lib/nearby.py then
answers "what's near this unit" locally from this file, so there is no request per
listing. Shops change slowly: rebuild every week or two, not every refresh.

Output: the profile's `amenities.file` (regions/<slug>_pois.json), compact
{"pois": {category: [[name, lat, lng(, 1 = Indian grocer)], ...]}}; restaurants keep coordinates only (the
dashboard shows a count for them, not names).

Usage:  py scripts/area/build_pois.py
"""
import datetime as dt
import json
import re
from pathlib import Path

import requests

import common

# Public Overpass instances, tried in order (the main one returns 502/504 when busy).
OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
MARGIN_LAT, MARGIN_LNG = 0.008, 0.010   # ~900 m / ~840 m: a 10-minute walk past the box

# category -> Overpass filters (each becomes nwr[...] over the box). Corner stores
# (shop=convenience, the bodegas) are left out on purpose: every unit would list five.
QUERIES = {
    "grocery": ['["shop"~"^(supermarket|grocery|greengrocer)$"]["name"]',
                # corner-store / deli / spice tags: kept only when the shop is Indian (see classify)
                # (filtered server-side to Indian names / cuisine, so the query stays light)
                '["shop"~"^(convenience|deli|spices|food)$"]["name"~"{INDIAN}",i]',
                '["shop"~"^(convenience|deli|spices|food)$"]["cuisine"~"indian",i]'],
    "gym": ['["leisure"="fitness_centre"]["name"]', '["leisure"="sports_centre"]["sport"~"fitness"]["name"]'],
    "coffee": ['["amenity"="cafe"]["name"]'],
    "restaurant": ['["amenity"="restaurant"]'],
    "laundromat": ['["shop"="laundry"]'],
}
# Indian grocers are listed first in the Grocery line (user, 2026-11-30). OSM rarely tags
# a shop's cuisine, so the name is checked too.
INDIAN = re.compile(r"patel|apna|india|desi|mandi|subzi|sabzi|bombay|mumbai|delhi|punjab|gujarat|kerala|"
                    r"madras|chennai|haldiram|masala|swad|kohinoor|bazaa?r|(^| )d-? ?mart|singh", re.I)   # "(^| )": DMart, not "Food Mart"


def is_indian(tags: dict) -> bool:
    tagged = " ".join(tags.get(k, "") for k in ("cuisine", "origin", "shop:origin", "description"))
    return "indian" in tagged.lower() or bool(INDIAN.search(tags.get("name") or ""))


NOT_GYM = re.compile(r"gymboree|gymnastics|kids|little|tumbl", re.I)   # children's places
NOT_COFFEE = {"bubble_tea", "ice_cream", "dessert", "frozen_yogurt", "juice"}


def classify(tags: dict) -> str | None:
    if tags.get("shop") in ("supermarket", "grocery", "greengrocer"):
        return "grocery"
    if tags.get("shop") in ("convenience", "deli", "spices", "food"):
        return "grocery" if is_indian(tags) else None
    if tags.get("leisure") in ("fitness_centre", "sports_centre"):
        return None if NOT_GYM.search(tags.get("name") or "") else "gym"
    if tags.get("amenity") == "cafe":
        cuisine = set((tags.get("cuisine") or "").split(";"))
        return None if cuisine & NOT_COFFEE else "coffee"
    if tags.get("amenity") == "restaurant":
        return "restaurant"
    if tags.get("shop") == "laundry" and tags.get("self_service") != "no":
        return "laundromat"
    return None


def main() -> None:
    cfg = common.load_config()
    reg = cfg["region"]
    out_rel = (reg.get("amenities") or {}).get("file")
    if not out_rel:
        raise SystemExit("active region has no `amenities.file` in its profile")
    b = reg["bounds"]
    s, n = b["lat"][0] - MARGIN_LAT, b["lat"][1] + MARGIN_LAT
    w, e = b["lng"][0] - MARGIN_LNG, b["lng"][1] + MARGIN_LNG
    box = f"({s},{w},{n},{e})"
    body = "".join(f"nwr{f.replace('{INDIAN}', INDIAN.pattern)}{box};" for fs in QUERIES.values() for f in fs)
    q = f"[out:json][timeout:120];({body});out center tags;"
    for url in OVERPASS:
        try:
            r = requests.post(url, data={"data": q}, timeout=180,
                              headers={"User-Agent": "house-hunting-amenities/1.0 (personal, low volume)"})
            r.raise_for_status()
            break
        except requests.RequestException as ex:
            print(f"  {url}: {ex}")
    else:
        raise SystemExit("every Overpass instance failed; try again later")
    pois = {k: [] for k in QUERIES}
    seen = set()
    shore = reg.get("east_shoreline")   # across the Hudson (Manhattan) is not walkable
    dropped = 0
    for el in r.json().get("elements", []):
        tags = el.get("tags") or {}
        cat = classify(tags)
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if not cat or lat is None or (el["type"], el["id"]) in seen:
            continue
        seen.add((el["type"], el["id"]))
        if shore and lng > common._shore_lng(lat, shore):
            dropped += 1
            continue
        name = None if cat == "restaurant" else (tags.get("name") or "").strip() or None
        row = [name, round(lat, 5), round(lng, 5)]
        if cat == "grocery" and is_indian(tags):
            row.append(1)   # 4th field = Indian grocer
        pois[cat].append(row)
    data = {"built": dt.date.today().isoformat(), "source": "OpenStreetMap contributors (Overpass API), ODbL",
            "box": [s, w, n, e], "pois": pois}
    path = Path(__file__).resolve().parents[2] / out_rel
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out_rel}: " + ", ".join(f"{k} {len(v)}" for k, v in pois.items())
          + f" ({dropped} across the Hudson dropped)")


if __name__ == "__main__":
    main()
