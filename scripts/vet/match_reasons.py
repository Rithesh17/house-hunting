"""Rewrite the location part of every kept listing's `match_reason` from the current
crime model, so the "Low Match" note always agrees with the area tier sync will publish.

The subagent's fit_score rates the UNIT only; geo.display_match() folds the area tier in
at sync time. Whenever that displayed Match is below 80 the dashboard shows match_reason,
so it must say why: the unit part (written at vetting) plus one deterministic
"Location: ..." sentence generated here. Re-run after the crime model or the
`match_factor`s change, and after each vetting wave:
    py scripts/vet/match_reasons.py
"""
import _paths  # noqa: F401  (puts scripts/<group>/ folders on sys.path)
import re

import db
import geo

LOW = 80  # same bar as apply_verdicts / sync: reasons are shown when Match < 80 (user, 2026-11-30)
LEGACY = re.compile(r"violent incidents|discount", re.I)   # old mild-model wording


def location_sentence(info, factor):
    tier = info["area_tier"]
    if tier == "ok":
        return ""
    cut = round((1 - factor) * 100)
    m = geo._crime_model()
    area = info.get("area_name") or "this area"
    score = info.get("crime_score")
    if score is None:   # outside Jersey City: town-level FBI rate
        return f"Location: {area} reports more violent crime per resident than Jersey City (FBI 2024), so Match is cut {cut}%."
    th = m["thresholds"]
    if tier == "avoid":
        return (f"Location: the block's weighted crime score ({score:g}) is in the worst {100 - th['avoid_pctile']}% of the city's "
                f"residential blocks (JCPD {m['period']['to'][:4]} data), so Match is cut {cut}%.")
    if score >= th["caution"]:
        return (f"Location: the block's weighted crime score ({score:g}) is above the city's "
                f"median for residential blocks (JCPD {m['period']['to'][:4]} data), so Match is cut {cut}%.")
    return (f"Location: it's in {area}, where violent crime per resident runs more than {m['floor_ratio']:g}x the city "
            f"average, so Match is cut {cut}%.")


def main():
    conn = db.connect()
    m = geo._crime_model()
    factors = (m["cfg"].get("match_factor") if m else None) or geo.MATCH_FACTOR
    rows = conn.execute("SELECT id, fit_score, match_reason, lat, lng, area, neighborhood FROM listings "
                        "WHERE status NOT IN ('rejected','removed','new')").fetchall()
    changed = 0
    for r in rows:
        info = geo.classify(r["lat"], r["lng"], r["area"], r["neighborhood"])
        fit = r["fit_score"] or 0
        shown = geo.display_match(fit, info["area_tier"])
        unit = re.sub(r"\s*Location:.*$", "", r["match_reason"] or "").strip()
        if LEGACY.search(unit):
            unit = ""
        if shown >= LOW:
            new = None
        else:
            if not unit:
                unit = f"The unit itself scores {fit}." if fit >= LOW else ""
            new = " ".join(x for x in (unit, location_sentence(info, factors.get(info["area_tier"], 1.0))) if x) or None
        if new != r["match_reason"]:
            conn.execute("UPDATE listings SET match_reason=? WHERE id=?", (new, r["id"]))
            changed += 1
    conn.commit()
    print(f"match_reason updated on {changed} of {len(rows)} listings")


if __name__ == "__main__":
    main()
