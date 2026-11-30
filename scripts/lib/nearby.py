"""Nearby amenities for a listing: the detail card's "Nearby" section.

Reads the region's OpenStreetMap amenities file (built by scripts/area/build_pois.py)
and answers locally, so there is no request per listing. Each line is one short
sentence; the 10-minute radius is explained once by the section's info tooltip, so
the lines don't repeat it.

Walking time = straight-line distance x DETOUR (street grid) at WALK_M_PER_MIN, which
is close enough on Jersey City / Hoboken's grid. Listing coordinates from Craigslist
are block-level, so times there are about +-2 minutes.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import common
import geo

WALK_M_PER_MIN = 80        # ~3 mph
DETOUR = 1.25              # street-grid walking vs straight line
RADIUS_MIN = 10            # "roughly within a 10 minute walk"
NEAR_MIN = 5               # restaurants are counted within a 5\u2011minute walk

LABELS = [("grocery", "Grocery"), ("gym", "Gym"), ("coffee", "Coffee"),
          ("restaurant", "Restaurants"), ("laundromat", "Laundromat")]

# Laundromat line (user, 2026-11-30): shown ONLY when the listing says plainly that there
# is no washer/dryer at all. Any laundry access (in-unit, shared, a building laundry
# room) or no mention of laundry -> no Laundromat line.
_NO_LAUNDRY = re.compile(r"\bno (on[- ]?site |in[- ]?unit |in[- ]?building |building )?(laundry|washers?|w/?d)\b|"
                         r"\blaundry:?\s*(none|not available|n/a)\b|\bwithout (a )?(washer|laundry)|"
                         r"\blaundromat (nearby|close by|around|down the|across|next door|on the corner)", re.I)
# Any mention of laundry access; a mention right after "no" / "without" doesn't count.
_ANY_LAUNDRY = re.compile(r"washer|dryer|\bw/d\b|laundry (room|facilit|on[- ]?site|in)|"
                          r"(in[- ]?unit|shared|common|coin|building|on[- ]?site|basement|free) laundry", re.I)
_NEGATED = re.compile(r"\b(no|without|not)\b[^.,;]{0,20}$", re.I)

_POIS = None


def _pois() -> dict:
    global _POIS
    if _POIS is None:
        rel = (common.cached_config()["region"].get("amenities") or {}).get("file")
        path = Path(__file__).resolve().parents[2] / rel if rel else None
        _POIS = json.loads(path.read_text(encoding="utf-8"))["pois"] if path and path.exists() else {}
    return _POIS


def walk_minutes(lat, lng, plat, plng) -> float:
    return geo.haversine_km(lat, lng, plat, plng) * 1000 * DETOUR / WALK_M_PER_MIN


def needs_laundromat(text: str | None) -> bool:
    """True only when the listing says there's no washer/dryer (neither in-unit nor shared)."""
    text = text or ""
    if not _NO_LAUNDRY.search(text):
        return False
    for m in _ANY_LAUNDRY.finditer(text):
        if not _NEGATED.search(text[max(0, m.start() - 25): m.start()]):
            return False   # some laundry access is mentioned
    return True


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _named(places, limit=3, preferred_max=0) -> tuple[str | None, list[str]]:
    """('Patel Brothers (4 min), Key Food (3 min) and ShopRite (6 min)', ['Patel Brothers (4 min)']):
    the nearest distinct names. Places flagged preferred (Indian grocers) come first, up to
    `preferred_max` of them, then the nearest others fill the line (preferred ones again if
    there aren't enough others). The second value lists the preferred entries shown, which
    the dashboard boxes lightly."""
    uniq, seen = [], set()
    for mins, name, flag in places:
        key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
        if not name or key in seen:
            continue
        seen.add(key)
        uniq.append((f"{name} ({max(1, round(mins))}\u00a0min)", bool(flag)))
    pref = [t for t, f in uniq if f][:preferred_max]
    rest = [(t, f) for t, f in uniq if t not in pref]
    pick = (pref + [t for t, f in rest if not f] + [t for t, f in rest if f])[:limit]
    flagged = {t for t, f in uniq if f}
    return (_join(pick) if pick else None), [t for t in pick if t in flagged]


def _rough(n: int) -> str:
    """A rough count: 1 -> '1', 4 -> '4–5', 16 -> '13–17', 45 -> '40+'."""
    if n <= 1:
        return str(n)
    for lo, hi in ((2, 3), (4, 5), (6, 8), (9, 12), (13, 17), (18, 25), (26, 39)):
        if n <= hi:
            return f"{lo}–{hi}"
    return "40+"


def for_listing(lat, lng, text: str | None = None) -> list[list[str]] | None:
    """[[label, sentence], ...] for the "Nearby" section, or None if nothing is close
    (or there are no coordinates / no amenities file)."""
    pois = _pois()
    if lat is None or lng is None or not pois:
        return None
    near = {}
    for cat, pts in pois.items():
        hits = sorted((walk_minutes(lat, lng, p[1], p[2]), p[0], len(p) > 3 and p[3]) for p in pts
                      if abs(p[1] - lat) < 0.012 and abs(p[2] - lng) < 0.015)
        near[cat] = [h for h in hits if h[0] <= RADIUS_MIN]
    lines = []
    for cat, label in LABELS:
        hits = near.get(cat) or []
        if not hits:
            continue
        if cat == "restaurant":
            n5 = sum(1 for h in hits if h[0] <= NEAR_MIN)
            if n5:
                s = f"{_rough(n5)} within a 5\u2011minute walk"
                if len(hits) > n5:
                    s += f" ({_rough(len(hits))} in all)"
            else:
                s = f"{_rough(len(hits))}, the closest {max(1, round(hits[0][0]))}\u00a0min away"
            lines.append([label, s])
        elif cat == "laundromat":
            if not needs_laundromat(text):
                continue
            s = _named(hits, limit=2)[0] or f"A laundromat ({max(1, round(hits[0][0]))}\u00a0min)"
            lines.append([label, s])
        else:
            # Grocery: Indian grocers first (user, 2026-11-30), at most two so a regular
            # supermarket still shows. Listed first only, not highlighted.
            s, _ = _named(hits, preferred_max=2 if cat == "grocery" else 0)
            if s:
                lines.append([label, s])
    return lines or None
