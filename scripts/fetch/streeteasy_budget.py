"""StreetEasy request budget for the by-hand gather (user 2026-12-02: a run hit StreetEasy's
"Press & Hold" bot check; future runs must not make too many calls).

This is bookkeeping only: it never touches the site. The LLM asks it before every StreetEasy page
load and does what it says.

    py scripts/fetch/streeteasy_budget.py start      # GO (prints the budget) or SKIP (exit 1)
    py scripts/fetch/streeteasy_budget.py load       # before EACH StreetEasy navigate: waits out the
                                                   # gap, then OK; exit 1 = budget spent, stop
    py scripts/fetch/streeteasy_budget.py blocked    # saw "Press & Hold" / an access wall: stop now,
                                                   # no retry; StreetEasy is skipped for COOLDOWN_H
    py scripts/fetch/streeteasy_budget.py status

Rules: one StreetEasy session per MIN_GAP_H hours (the 4-hourly task gathers it every other
run), at most MAX_LOADS page loads per session (warm-up + page 1 of each search + a couple of
detail pages), at least GAP_S seconds between loads, and a COOLDOWN_H pause after any bot check.
"""
import _paths  # noqa: F401
import sys
import time
from datetime import datetime, timedelta, timezone

import db

MIN_GAP_H = 8        # hours between StreetEasy sessions
MAX_LOADS = 7        # page loads per session (StreetEasy pages, warm-up included)
GAP_S = 45           # seconds between StreetEasy page loads
COOLDOWN_H = 24      # hours to stay away after a bot check

K_SESSION, K_LOADS, K_LAST, K_BLOCK = ("se_session_started", "se_session_loads",
                                       "se_last_load", "se_blocked_until")


def _ts(conn, key):
    v = db.get_meta(conn, key)
    return datetime.fromisoformat(v) if v else None


def _now():
    return datetime.now(timezone.utc)


def start(conn):
    now = _now()
    blocked = _ts(conn, K_BLOCK)
    if blocked and now < blocked:
        print(f"SKIP StreetEasy: cooling down after a bot check until {blocked.astimezone():%Y-%m-%d %H:%M}")
        return 1
    last = _ts(conn, K_SESSION)
    if last and now - last < timedelta(hours=MIN_GAP_H):
        nxt = last + timedelta(hours=MIN_GAP_H)
        print(f"SKIP StreetEasy: last gathered {last.astimezone():%H:%M}; next allowed after {nxt.astimezone():%Y-%m-%d %H:%M}")
        return 1
    db.set_meta(conn, K_SESSION, now.isoformat(timespec="seconds"))
    db.set_meta(conn, K_LOADS, 0)
    conn.commit()
    print(f"GO StreetEasy: up to {MAX_LOADS} page loads this session, {GAP_S}s apart "
          f"(call `load` before each one). Page 1 of each search only.")
    return 0


def load(conn):
    last_session = _ts(conn, K_SESSION)
    if not last_session or _now() - last_session > timedelta(hours=2):
        print("STOP: no open StreetEasy session (run `start` first)")
        return 1
    blocked = _ts(conn, K_BLOCK)
    if blocked and _now() < blocked:
        print("STOP: StreetEasy is cooling down after a bot check")
        return 1
    n = int(db.get_meta(conn, K_LOADS, 0) or 0)
    if n >= MAX_LOADS:
        print(f"STOP: StreetEasy budget spent ({n}/{MAX_LOADS} loads). Leave the rest for a later run.")
        return 1
    prev = _ts(conn, K_LAST)
    if prev:
        wait = GAP_S - (_now() - prev).total_seconds()
        if wait > 0:
            time.sleep(wait)
    db.set_meta(conn, K_LOADS, n + 1)
    db.set_meta(conn, K_LAST, _now().isoformat(timespec="seconds"))
    conn.commit()
    print(f"OK load {n + 1}/{MAX_LOADS}")
    return 0


def blocked(conn):
    until = _now() + timedelta(hours=COOLDOWN_H)
    db.set_meta(conn, K_BLOCK, until.isoformat(timespec="seconds"))
    db.set_meta(conn, K_LOADS, MAX_LOADS)
    conn.commit()
    print(f"Recorded: StreetEasy skipped until {until.astimezone():%Y-%m-%d %H:%M}. Stop StreetEasy now; do not retry.")
    return 0


def status(conn):
    for k in (K_SESSION, K_LOADS, K_LAST, K_BLOCK):
        print(f"{k} = {db.get_meta(conn, k)}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    fn = {"start": start, "load": load, "blocked": blocked, "status": status}.get(cmd)
    if not fn:
        sys.exit(__doc__)
    sys.exit(fn(db.connect()))
