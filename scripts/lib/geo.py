"""Classify a listing's area into one of three tiers: 'avoid' | 'caution' | 'ok'.

The user wants prime residential SF (Richmond, Sunset, Noe, Pac Heights, …) to be
a LEVEL field ranked purely by MATCH (fit) — no favorite/preferred weighting among
them. Two area distinctions sit on top of that level field:

  - 'avoid'   — UNSAFE areas (Tenderloin + Chinatown + Lower Nob Hill/Tendernob +
                the SoMa-6th/Mid-Market/Union-Square core + Bayview/Hunters Point +
                Sunnydale). Sunk to the bottom, badged, excluded from Featured +
                Telegram, and DELETED by purge_db.
  - 'caution' — formerly-avoid border areas that research shows are OK-but-not-prime
                (upper Polk, Financial District/Jackson Square, the eastern SoMa
                waterfront — Rincon Hill/South Beach/East Cut — and Visitacion
                Valley's residential remainder). SURFACED and kept, but MATCH is
                discounted and they rank as a group BELOW every prime ('ok') area —
                "okay, but not as good as the Richmond."
  - 'ok'      — everything else: the prime, level-field residential SF.

A listing's area is determined from its ACTUAL location. `fetch_detail.py` geocodes
the street address (when the post gives one) to PRECISE coords + a neighbourhood
name; otherwise we fall back to the post's area text. A listing is 'avoid' if its
name matches the unsafe list OR its coords fall in an unsafe zone; else 'caution'
if it matches the caution names/zones; else 'ok'. AVOID always wins over CAUTION
(e.g. lower Polk is inside the Tenderloin zone -> avoid, even though "Polk Gulch"
is a caution name). The model lives in config.yaml under `unsafe:` and `caution:`.
"""
from __future__ import annotations

import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
import json
from pathlib import Path

import math

import common

_cfg_cache: dict = {}


def _tier_cfg(key: str) -> dict:
    """Cached {names, zones} block from config.yaml for 'unsafe' or 'caution'."""
    if key not in _cfg_cache:
        _cfg_cache[key] = common.cached_config().get(key, {}) or {}
    return _cfg_cache[key]


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


# ---- BART proximity (commute metric) ------------------------------------------
# The user commutes by BART, so distance to the nearest station is a real signal —
# both in the East Bay (Berkeley) and in the SF stations they'd rely on from the
# Outer Mission / south-SF side. nearest_bart() works for ANY coord (SF or East Bay).
# Official gtfs_latitude/gtfs_longitude from BART's own API (api.bart.gov, cmd=stns)
# — an authoritative reference, not eyeballed.
BART_STATIONS = [
    # Berkeley
    ("North Berkeley BART", 37.873967, -122.283440),
    ("Downtown Berkeley BART", 37.870104, -122.268133),
    ("Ashby BART", 37.852803, -122.270062),
    # SF commute corridor (Outer Mission / south SF + downtown)
    ("Daly City BART", 37.706121, -122.469081),
    ("Balboa Park BART", 37.721585, -122.447506),
    ("Glen Park BART", 37.733064, -122.433817),
    ("24th St Mission BART", 37.752470, -122.418143),
    ("16th St Mission BART", 37.765062, -122.419694),
    ("Civic Center BART", 37.779732, -122.414123),
    ("Powell St BART", 37.784471, -122.407974),
    ("Montgomery St BART", 37.789405, -122.401066),
    ("Embarcadero BART", 37.792874, -122.397020),
]


def nearest_bart(lat, lng) -> dict | None:
    """Nearest BART station to (lat,lng): {station, km}. None if no coords."""
    if lat is None or lng is None:
        return None
    name, d = min(((n, haversine_km(lat, lng, sla, sln))
                   for n, sla, sln in BART_STATIONS), key=lambda x: x[1])
    return {"station": name, "km": round(d, 2)}


# ---- East Bay / Berkeley (crime-zone model, like SF) ---------------------------
# Berkeley city only (no Oakland, per the user). SAFETY is now DECOUPLED from BART
# distance: a Berkeley coord is classified by CRIME ZONES (config.yaml `berkeley:`,
# encoded from the NeighborhoodScout Berkeley map + Berkeley PD) exactly like SF —
# west/south flats = avoid/caution, the hills + North Berkeley + Elmwood + Westbrae
# + Albany = ok. Oakland (south of the city line) is still excluded. BART proximity
# is a separate FIT signal (nearest_bart()), NOT a safety gate.
_OAKLAND_LINE_LAT = 37.846     # Alcatraz Ave — south of this is Oakland (excluded)
_EASTBAY_LNG = -122.34         # coords east of this are across the bay (not SF)


def _berkeley_cfg() -> dict:
    if "berkeley" not in _cfg_cache:
        _cfg_cache["berkeley"] = common.load_config().get("berkeley", {}) or {}
    return _cfg_cache["berkeley"]


def _eastbay_tier(lat, lng) -> dict | None:
    """Classify an East Bay coordinate by CRIME ZONES (not BART distance). None when
    not east of the bay (SF falls through to SF logic). Oakland (south of the city
    line) -> avoid; else Berkeley unsafe_zones -> avoid, caution_zones -> caution,
    otherwise -> ok (safe Berkeley)."""
    if lat is None or lng is None or lng <= _EASTBAY_LNG:
        return None
    if lat < _OAKLAND_LINE_LAT:                       # Oakland — excluded per the user
        return {"area_tier": "avoid", "area_name": "Oakland (excluded)", "unsafe": True}
    bcfg = _berkeley_cfg()
    for z in bcfg.get("unsafe_zones", []):
        if haversine_km(lat, lng, z["lat"], z["lng"]) <= z.get("radius_km", 0.8):
            return {"area_tier": "avoid", "area_name": z["name"], "unsafe": True}
    for z in bcfg.get("caution_zones", []):
        if haversine_km(lat, lng, z["lat"], z["lng"]) <= z.get("radius_km", 0.6):
            return {"area_tier": "caution", "area_name": z["name"], "unsafe": False}
    return {"area_tier": "ok", "area_name": "Berkeley", "unsafe": False}


def _name_hit(text: str | None, cfg: dict) -> str | None:
    """The matched area name if any of cfg's name substrings is in `text`."""
    if not text:
        return None
    low = text.lower()
    for name in cfg.get("names", []):
        if name and name in low:
            return name
    return None


def _zone_hit(lat, lng, cfg: dict) -> dict | None:
    """The first of cfg's zones whose radius contains (lat, lng), if any."""
    if lat is None or lng is None:
        return None
    for z in cfg.get("zones", []):
        if haversine_km(lat, lng, z["lat"], z["lng"]) <= z.get("radius_km", 0.6):
            return z
    return None


def _match(area_text, place_name, lat, lng, cfg) -> tuple:
    """(name_hit, zone) for a tier config against name text + coords."""
    return (_name_hit(place_name, cfg) or _name_hit(area_text, cfg),
            _zone_hit(lat, lng, cfg))


# --- official-data crime model (regions with `crime_model:`, e.g. jersey_city) -------
# Built by scripts/area/build_crime_model.py from official sources (JCPD IMPACT incidents,
# Jersey City open-data neighborhood polygons + 2020 tracts, Census TIGER town
# boundaries, FBI 2024 town rates). Replaces hand-drawn name/zone circles.
_CRIME = None


def _crime_model() -> dict | None:
    global _CRIME
    if _CRIME is None:
        cfg = common.cached_config()["region"].get("crime_model")
        if not cfg:
            _CRIME = {}
        else:
            path = Path(__file__).resolve().parents[2] / cfg["file"]
            _CRIME = json.loads(path.read_text(encoding="utf-8")) | {"cfg": cfg}
    return _CRIME or None


def _in_ring(x, y, ring) -> bool:
    c, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]; xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi:
            c = not c
        j = i
    return c


def _in_geom(lng, lat, geom) -> bool:
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return any(_in_ring(lng, lat, p[0]) and not any(_in_ring(lng, lat, h) for h in p[1:]) for p in polys)


def neighborhood(lat, lng) -> dict | None:
    """Official place for coords: {town, area, name}. Inside Jersey City `area` is one
    of the city's 6 official areas (Downtown, Heights, ...) and `name` the official
    neighborhood (Hamilton Park, ...); elsewhere area = name = the TIGER town."""
    m = _crime_model()
    if not m or lat is None or lng is None:
        return None
    for n in m["neighborhoods"]:
        if _in_geom(lng, lat, n["geometry"]):
            return {"town": "Jersey City", "area": n["area"], "name": n["name"]}
    for t in m["towns"]:
        if _in_geom(lng, lat, t["geometry"]):
            return {"town": t["name"], "area": t["name"], "name": t["name"]}
    return None


def local_score(lat, lng) -> float:   # superseded by incident_counts (2026-11-30); kept for reference
    """Severity-weighted JCPD incidents (current year to date) around the coords: full
    weight within radius_mi, half weight out to outer_mi (see build_crime_model.py)."""
    m = _crime_model()
    r1, r2 = m["radius_mi"] * 1.609344, m["outer_mi"] * 1.609344
    s = 0.0
    for a, b, w in m["weighted_points"]:
        if abs(a - lat) < 0.009 and abs(b - lng) < 0.012:
            d = haversine_km(lat, lng, a, b)
            s += w if d <= r1 else w / 2 if d <= r2 else 0
    return round(s, 2)


GUNFIRE_W, VIOLENT_W = (3, 4, 5), (1, 2)   # weights in the model: shots fired / shooting hit /
                                           # homicide; aggravated assault / robbery + rape


def incident_counts(lat, lng) -> dict:
    """JCPD incidents around the coords in the model period: gunfire (homicide, shooting
    hit, shots fired) within near_mi and far_mi, violent (robbery, rape, aggravated
    assault) within near_mi. The weights stored per point identify the type."""
    m = _crime_model()
    cfg = m["cfg"]
    near, far = cfg.get("near_mi", 0.25) * 1.609344, cfg.get("far_mi", 0.5) * 1.609344
    c = {"gunfire_near": 0, "gunfire_far": 0, "violent_near": 0, "violent_far": 0}
    for a, b, w in m["weighted_points"]:
        if abs(a - lat) > 0.009 or abs(b - lng) > 0.012:
            continue
        d = haversine_km(lat, lng, a, b)
        if w in GUNFIRE_W:
            c["gunfire_near"] += d <= near
            c["gunfire_far"] += d <= far
        elif w in VIOLENT_W:
            c["violent_near"] += d <= near
            c["violent_far"] += d <= far   # shown in the hover only; the rules use violent_near
    return c


def _crime_tier(lat, lng, m) -> dict:
    """Safe ('ok') / caution / avoid from the incidents around the block (rules in the
    profile's crime_model: safe / avoid / absolute). `unsafe` = absolute avoid: the only
    tier that is purged; plain avoid stays on the dashboard with an Avoid box."""
    cfg = m["cfg"]
    place = neighborhood(lat, lng)
    if not place:
        return {"area_tier": "ok", "area_name": common.cached_config()["region"].get("label"), "unsafe": False}
    if place["town"] != "Jersey City":   # no block-level data: town rule from the profile
        tier = (cfg.get("towns") or {}).get(place["town"], cfg.get("town_default", "caution"))
        return {"area_tier": tier, "area_name": place["area"], "unsafe": False, "town_rule": True}
    c = incident_counts(lat, lng)
    ab, av, sf = cfg["absolute"], cfg["avoid"], cfg["safe"]
    absolute = c["gunfire_near"] >= ab["gunfire_near_min"] or c["violent_near"] >= ab["violent_near_min"]
    if absolute or c["gunfire_near"] >= av["gunfire_near_min"] or c["violent_near"] >= av["violent_near_min"]:
        tier = "avoid"
    elif (c["gunfire_near"] <= sf["gunfire_near_max"] and c["gunfire_far"] <= sf["gunfire_far_max"]
          and c["violent_near"] <= sf["violent_near_max"]):
        tier = "ok"
    else:
        tier = "caution"
    floored = tier == "ok" and place["area"] in m.get("caution_floor_areas", [])
    if floored:
        tier = "caution"   # high-crime official area: never better than caution
    return {"area_tier": tier, "area_name": place["area"], "unsafe": absolute, "floored": floored, **c}


def area_note(info: dict) -> str | None:
    """The detail view's safety box hover: what the rating is based on, one line per
    newline. The LAST line is the data source (the dashboard shows it in small text)."""
    m = _crime_model()
    if not m or not info:
        return None
    yr = m["period"]["to"][:4]
    if info.get("town_rule"):
        r = (m.get("town_rates_2024") or {}).get(info.get("area_name"), {})
        jc = (m.get("town_rates_2024") or {}).get("Jersey City", {})
        if r.get("violent_per_100k") and jc.get("violent_per_100k"):
            return (f"{info['area_name']} publishes no block-level data.\nTown-wide, its violent crime rate is "
                    f"{r['violent_per_100k'] / jc['violent_per_100k']:.1f}x Jersey City's.\n"
                    f"Data from the FBI Crime Data Explorer, 2024")
        return f"{info.get('area_name')} publishes no block-level data; rated from the town as a whole.\nFBI 2024"
    if "gunfire_near" not in info:
        return None
    # the counts themselves go out as area_counts (a table in the hover); the note keeps
    # only the extra context and the source line
    lines = []
    if info.get("floored"):
        lines.append(f"{info['area_name']} as a whole has a high violent-crime rate, so it is rated Caution at best.")
    lines.append(f"Data gathered from the Jersey City Police Department in {yr} so far")
    return "\n".join(lines)


def area_counts(info: dict) -> dict | None:
    """Gunfire and assault/robbery counts around a Jersey City block, for the hover's
    table: {"quarter": [gunfire, violent], "half": [gunfire, violent]}. None outside JC."""
    if not info or "gunfire_near" not in info:
        return None
    return {"quarter": [info["gunfire_near"], info["violent_near"]],
            "half": [info["gunfire_far"], info.get("violent_far", 0)]}


def nearest_midtown_path(lat, lng) -> tuple[str | None, float | None]:
    """(station name, straight-line miles) to the nearest PATH station with Midtown
    service (profile `path_stations`, `midtown: true`)."""
    stations = [s for s in (common.cached_config()["region"].get("path_stations") or []) if s.get("midtown")]
    if lat is None or lng is None or not stations:
        return None, None
    best = min(stations, key=lambda s: haversine_km(lat, lng, s["lat"], s["lng"]))
    return best["name"], round(haversine_km(lat, lng, best["lat"], best["lng"]) / 1.609344, 2)


def beyond_path_range(lat, lng) -> str | None:
    """Reject reason when coords are farther than the profile's `max_path_miles` from a
    Midtown PATH station (the user's walkability rule), else None."""
    limit = common.cached_config()["region"].get("max_path_miles")
    if not limit or lat is None or lng is None:
        return None
    name, mi = nearest_midtown_path(lat, lng)
    return f">{limit} mi from Manhattan-bound PATH ({name} {mi} mi)" if mi is not None and mi > limit else None


def classify(lat, lng, area_text: str | None = None,
             place_name: str | None = None) -> dict:
    """Return {area_tier, area_name, unsafe}; area_tier is 'avoid' | 'caution' | 'ok'.

    AVOID (unsafe) wins first: name match against the unsafe list OR coords in an
    unsafe zone. Else CAUTION: name/zone match against the caution config. Else OK.
    The coords should be the precise geocoded-address coords when the post supplied
    an address (see fetch_detail.py); otherwise the name match is the primary signal.
    """
    # East Bay (across the bay) is a separate world: only safe near-BART Berkeley is
    # `ok`, the rest is `avoid`. SF coords (lng <= -122.34) fall through to SF logic.
    # Non-legacy region profiles (regions/<slug>.yaml) carry their own unsafe/caution
    # model (overlaid by common.load_config) and skip the SF-specific East Bay branch.
    legacy = common.region_is_legacy()
    m = None if legacy else _crime_model()
    if m and lat is not None and lng is not None:
        return _crime_tier(lat, lng, m)
    # Profiles may use `area` as a display label (e.g. nearest PATH station). Such a
    # label is not a neighbourhood, so it must not drive the safety-tier name match.
    lbls = {x.lower() for x in (common.cached_config()["region"].get("area_display_labels") or [])}
    if area_text and area_text.strip().lower() in lbls:
        area_text = None
    eb = _eastbay_tier(lat, lng) if legacy else None
    if eb is not None:
        return eb
    nh, zh = _match(area_text, place_name, lat, lng, _tier_cfg("unsafe"))
    if nh or zh:
        label = (zh["name"] if zh else None) or place_name or area_text or nh
        return {"area_tier": "avoid", "area_name": label, "unsafe": True}
    nh, zh = _match(area_text, place_name, lat, lng, _tier_cfg("caution"))
    if nh or zh:
        label = (zh["name"] if zh else None) or place_name or area_text or nh
        return {"area_tier": "caution", "area_name": label, "unsafe": False}
    return {"area_tier": "ok",
            "area_name": place_name or area_text or (
                "San Francisco" if legacy
                else common.cached_config()["region"].get("label")),
            "unsafe": False}


def near_safe(lat, lng, miles: float = 0.25) -> bool:
    """True when a Safe ('ok') block lies within `miles` of a Caution unit, e.g. the Heights
    edge by Hoboken or Downtown blocks next to Newport (user, 2026-12-01: the Telegram 'best
    listings' message takes Safe units and Caution units close to Safe areas). Samples 8
    bearings on two rings; points off land (the river) are skipped."""
    if lat is None or lng is None:
        return False
    import math
    for r in (miles / 2, miles):
        dlat = r / 69.0
        dlng = r / (69.0 * math.cos(math.radians(lat)))
        for k in range(8):
            a = math.radians(45 * k)
            plat, plng = lat + dlat * math.cos(a), lng + dlng * math.sin(a)
            if not neighborhood(plat, plng):
                continue
            if classify(plat, plng)["area_tier"] == "ok":
                return True
    return False


# Area-aware MATCH multipliers: 'avoid' reads as a low match (≤30); 'caution' is
# clearly discounted (okay, not prime); 'ok' is full.
MATCH_FACTOR = {"avoid": 0.3, "caution": 0.7, "ok": 1.0}
AVOID_MATCH_FACTOR = MATCH_FACTOR["avoid"]  # back-compat alias


def display_match(fit_score, area_tier) -> int:
    """Area-aware MATCH for display/ranking. The subagent scores fit on the unit
    alone (size/condition/value); this folds the area in so an UNSAFE area reads as
    a low match and a CAUTION area reads as a discounted one — a fine unit in a
    lesser-for-you area is a lesser fit. Trust (legit_score) is untouched: it
    measures scam-risk, not desirability."""
    m = None if common.region_is_legacy() else _crime_model()
    factors = (m["cfg"].get("match_factor") if m else None) or MATCH_FACTOR
    return round((fit_score or 0) * factors.get(area_tier, 1.0))




