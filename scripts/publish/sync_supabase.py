"""Push the local SQLite listings up to Supabase for the public dashboard.

Design: keep the cloud SMALL. We send ONE row per deduped unit (the cluster
primary), carrying only identity, display essentials, remote photo URLs, and
Claude's verdict (scores / summary / recommendation / red flags). The verbatim
post body is NOT uploaded — the dossier links out to the source post. The other
source posts of a unit are embedded in `sources` so the dashboard can list them.

Auth: writes use the service_role key (bypasses RLS); the dashboard reads with
the public anon key (RLS allows SELECT only). Run after vetting + dedup:

    py scripts/publish/sync_supabase.py

It upserts current primaries and deletes cloud rows that no longer exist locally
(removed / re-clustered), so the cloud mirrors local state.
"""
from __future__ import annotations

import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
import json
from pathlib import Path
import math
import re
import os
import sys
from collections import defaultdict

import requests
from urllib.parse import quote
from dotenv import load_dotenv

import common
import db
import geo
import nearby

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(ROOT, ".env"))

SUPABASE_URL = os.getenv("SUPABASE_URL")
SERVICE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
REST = f"{SUPABASE_URL}/rest/v1/listings" if SUPABASE_URL else None

# Listings in these states are never published to the cloud/dashboard read-model.
# "closed" = a lead we pursued and finished with: kept locally so the
# unit-level resend guard still sees it, but not shown on the dashboard.
# "new" = pulled but not yet vetted: only vetted listings are ever published.
SKIP_STATUS = {"new", "rejected", "removed", "closed"}

# The detail view's Low Trust / Low Match sections appear below this score (user, 2026-11-30).
REASON_BAR = 80


def _json_list(val):
    if not val:
        return []
    if isinstance(val, list):
        return val
    try:
        out = json.loads(val)
        return out if isinstance(out, list) else []
    except (ValueError, TypeError):
        return []


def _source_entry(d: dict) -> dict:
    return {
        # the post's real local id: hydrate restores folded duplicates under it (a
        # Zumper/StreetEasy URL does not carry the id, so it can't be derived from it)
        "id": d.get("id"),
        "url": d.get("url"), "source": d.get("source"), "price": d.get("price"),
        "fit_score": d.get("fit_score"), "legit_score": d.get("legit_score"),
        "legit_label": d.get("legit_label"), "area": d.get("area"),
        "room_type": d.get("room_type"), "title": d.get("title"),
    }


_UNIT_RE = re.compile(r"\s+(#|apt\.?|apartment|unit|ste\.?|suite|fl\.?|floor|ph|penthouse)\s*[\w-]*$", re.I)


def short_address(addr: str | None) -> str | None:
    """'112 Waverly St Floor 1, Jersey City, NJ 07306' -> '112 Waverly St, Jersey City'."""
    if not addr:
        return None
    parts = [p.strip() for p in addr.split(",") if p.strip()]
    street = re.sub(r"\s+#\s*[\w-]+$", "", _UNIT_RE.sub("", parts[0] if parts else "")).strip()
    city = parts[1] if len(parts) > 1 else ""
    if re.fullmatch(r"[A-Z]{2}(\s+\d{5})?", city):
        city = ""
    if re.match(r"(apt|unit|#|fl|floor|ste|suite)\b", city, re.I):
        city = parts[2] if len(parts) > 2 else ""
    return ", ".join(x for x in (street, city) if x) or None


def split_address(addr: str | None) -> tuple[str | None, str | None]:
    """'112 Waverly St Floor 1, Jersey City, NJ 07306' -> ('112 Waverly St', 'Jersey City, NJ 07306')."""
    if not addr:
        return None, None
    parts = [p.strip() for p in addr.split(",") if p.strip()]
    street = re.sub(r"\s+#\s*[\w-]+$", "", _UNIT_RE.sub("", parts[0])).strip() or None
    rest = parts[1:]
    if rest and re.match(r"(apt|unit|#|fl|floor|ste|suite)\b", rest[0], re.I):
        rest = rest[1:]
    return street, ", ".join(rest) or None


def region_of(neighborhood: str | None) -> str | None:
    """'Hilltop / Journal Square, Jersey City' -> 'Hilltop'."""
    if not neighborhood:
        return None
    return neighborhood.split(",")[0].split("/")[0].strip() or None


def walk_url(lat, lng, address: str | None) -> str | None:
    """Google Maps walking directions: nearest Midtown PATH station -> the listing.

    A public Maps URL (https://developers.google.com/maps/documentation/urls), so no API
    key and no request from us; Google computes the route when someone opens the link.
    The origin uses station coordinates (names like "Hoboken" are ambiguous)."""
    name, _ = nearest_midtown_path(lat, lng)
    st = next((s for s in common.cached_config()["region"].get("path_stations") or [] if s["name"] == name), None)
    if not st:
        return None
    dest = address or f"{lat},{lng}"
    return ("https://www.google.com/maps/dir/?api=1&travelmode=walking"
            f"&origin={st['lat']},{st['lng']}&destination={quote(dest)}")


nearest_midtown_path = geo.nearest_midtown_path


def write_path_stations() -> None:
    """dashboard/path-stations.json: the profile's PATH stations, for the map's station
    markers (kept in step with the coordinates the distances are computed from)."""
    stations = common.cached_config()["region"].get("path_stations") or []
    out = Path(__file__).resolve().parents[2] / "dashboard" / "path-stations.json"
    out.write_text(json.dumps([{k: s[k] for k in ("name", "lat", "lng", "midtown")} for s in stations], indent=1),
                   encoding="utf-8")


def build_rows(conn) -> list[dict]:
    rows = conn.execute("SELECT * FROM listings").fetchall()
    objs = {}
    for r in rows:
        d = db.row_to_dict(r)
        if d.get("status") in SKIP_STATUS:
            continue
        objs[d["id"]] = d

    # cluster by dup_group; one row per primary (best fit/legit in the cluster)
    groups = defaultdict(list)
    for d in objs.values():
        groups[d.get("dup_group") or d["id"]].append(d)

    out = []
    for gid, members in groups.items():
        members.sort(key=lambda m: (m.get("fit_score") or -1,
                                    m.get("legit_score") or -1), reverse=True)
        primary = objs.get(gid, members[0])
        # Area tier ('ok' = Safe / 'caution' / 'avoid'). Classify from the listing's
        # actual location — the geocoded/post neighbourhood name + coords.
        area = geo.classify(primary.get("lat"), primary.get("lng"),
                            primary.get("area"), primary.get("neighborhood"))
        row = {
            "id": primary["id"],
            "area_tier": area["area_tier"],
            # what the Safe / Caution / Avoid box is based on (its hover text)
            "area_note": geo.area_note(area),
            "area_counts": geo.area_counts(area),   # gunfire / assaults-robberies table in that hover
            "source": primary.get("source"),
            "url": primary.get("url"),
            "title": primary.get("title"),
            "price": primary.get("price"),
            "room_type": primary.get("room_type"),
            "bedrooms": primary.get("bedrooms"),
            "bathrooms": primary.get("bathrooms"),
            "sqft": primary.get("sqft"),
            "area": primary.get("area"),
            "neighborhood": primary.get("neighborhood"),
            "address": primary.get("address"),
            "lat": primary.get("lat"),
            "lng": primary.get("lng"),
            "image_urls": _json_list(primary.get("image_urls")),
            "phone": primary.get("phone"),
            "reply_email": primary.get("reply_email"),
            "contact_name": primary.get("contact_name"),
            "contact_details": primary.get("contact_details"),
            "building_name": primary.get("building_name"),
            "short_address": short_address(primary.get("address")),
            "street": split_address(primary.get("address"))[0],
            "locality": split_address(primary.get("address"))[1],
            "region": (geo.neighborhood(primary.get("lat"), primary.get("lng")) or {}).get("area")
                      or region_of(primary.get("neighborhood")),
            "path_station": nearest_midtown_path(primary.get("lat"), primary.get("lng"))[0],
            "path_miles": nearest_midtown_path(primary.get("lat"), primary.get("lng"))[1],
            "walk_url": walk_url(primary.get("lat"), primary.get("lng"), primary.get("address")),
            # "Nearby" section: [[label, sentence], ...] from OpenStreetMap (scripts/lib/nearby.py);
            # every source post of the unit is read for in-unit laundry.
            "nearby": nearby.for_listing(primary.get("lat"), primary.get("lng"),
                                         " ".join(f"{m.get('description') or ''} {m.get('verdict_summary') or ''}"
                                                  for m in members)),
            "legit_score": primary.get("legit_score"),
            "legit_label": primary.get("legit_label"),
            "red_flags": _json_list(primary.get("red_flags")),
            # MATCH is area-aware: unsafe areas read low even if the unit is nice
            # (the local fit_score stays the raw unit score).
            "fit_score": geo.display_match(primary.get("fit_score"), area["area_tier"]),
            "verdict_summary": primary.get("verdict_summary"),
            # what the unit lacks: union over every source post of the unit (each was tagged
            # from its own text/site facts, so one site may state what another omits)
            "unit_tags": db.clean_tags([t for m in members for t in _json_list(m.get("unit_tags"))]),
            "recommendation": primary.get("recommendation"),
            # Low Trust / Low Match notes: shown only when that score is below REASON_BAR.
            "trust_reason": primary.get("trust_reason") if (primary.get("legit_score") or 0) < REASON_BAR else None,
            "match_reason": (primary.get("match_reason")
                             if (geo.display_match(primary.get("fit_score"), area["area_tier"]) or 0) < REASON_BAR else None),
            "status": primary.get("status"),
            "sources": [_source_entry(m) for m in members],
            "first_seen_at": primary.get("first_seen_at"),
        }
        out.append(row)
    return out


def _headers(extra: dict | None = None) -> dict:
    h = {"apikey": SERVICE_KEY, "Authorization": f"Bearer {SERVICE_KEY}",
         "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h


def upsert(rows: list[dict]) -> None:
    # chunked bulk upsert (merge on id)
    for i in range(0, len(rows), 200):
        chunk = rows[i:i + 200]
        r = requests.post(
            f"{REST}?on_conflict=id",
            headers=_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
            data=json.dumps(chunk), timeout=60)
        if r.status_code >= 300:
            raise SystemExit(f"upsert failed {r.status_code}: {r.text[:500]}")


def delete_stale(current_ids: set[str]) -> int:
    r = requests.get(f"{REST}?select=id", headers=_headers(), timeout=60)
    r.raise_for_status()
    cloud_ids = {row["id"] for row in r.json()}
    stale = sorted(cloud_ids - current_ids)
    for i in range(0, len(stale), 100):
        chunk = stale[i:i + 100]
        inlist = ",".join(f'"{x}"' for x in chunk)
        dr = requests.delete(f"{REST}?id=in.({inlist})",
                             headers=_headers({"Prefer": "return=minimal"}), timeout=60)
        if dr.status_code >= 300:
            raise SystemExit(f"delete failed {dr.status_code}: {dr.text[:300]}")
    return len(stale)


def main() -> None:
    if not SUPABASE_URL or not SERVICE_KEY:
        raise SystemExit("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY not set in .env")
    conn = db.connect()
    rows = build_rows(conn)
    write_path_stations()
    conn.close()
    ids = {row["id"] for row in rows}
    upsert(rows)
    removed = delete_stale(ids)
    print(f"Supabase sync: upserted {len(rows)} unit(s), removed {removed} stale. "
          f"Cloud now mirrors local.")


if __name__ == "__main__":
    main()
