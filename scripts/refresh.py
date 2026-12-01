"""One-shot incremental refresh of the deterministic pipeline:

    py scripts/refresh.py                  # SCRIPTED sources (Craigslist + Zumper)
    py scripts/refresh.py --no-browser     # don't auto-launch chromerpc
    py scripts/refresh.py --teardown-chromerpc  # stop the chromerpc we launched + rm temp

Only Craigslist + Zumper are scripted. **Zillow + Apartments.com are gathered BY
HAND** by the LLM driving headful chromerpc directly (no scrapers) — see
MANUAL_SOURCES.md. (Their old scrapers were deleted: they were bot-walled + brittle,
and it is a tiny daily list not worth a script.) chromerpc is still launched here
because Zumper detail + the CL contact fetch + the manual Zillow/Apartments gather
all need it.

Runs, in order:
  0. Launch HEADFUL chromerpc on :50051 if not already up (backs Zumper detail, the
     CL contact fetch, and the manual Zillow/Apartments gather — all bot-walled
     against headless). Self-contained: if no prebuilt binary is found (CHROMERPC_BIN
     / a repo-local bin/), it git-clones chromerpc into an OS temp dir and `go build`s
     it, then launches that. The launch is recorded (data/.chromerpc_runtime.json);
     call `--teardown-chromerpc` once ALL stages are done to stop it + delete the temp
     clone. OS-independent (tempfile + git + go; needs git + a Go toolchain only
     when building from source). CHROME_BIN overrides Chrome auto-detection.
  1. Hydrate local DB from Supabase (scripts/publish/hydrate_from_supabase.py)
  2. Craigslist incremental pull    (scripts/fetch/fetch_listings.py, SF only)
  3. Zumper pin-pull, SF only        (scripts/fetch/fetch_zumper.py --region sf; stubs only,
                                       no detail — see MANUAL_SOURCES.md)
  4. Detail + photos + hard gates    (scripts/fetch/fetch_detail.py --all-new)
  5. Prune taken-down listings       (scripts/fetch/check_links.py)
  6. Dedupe across sources           (scripts/vet/dedup.py)
  7. Stage-2 research bundles        (scripts/vet/research.py --all-new)
  8. Publish to Supabase             (scripts/publish/sync_supabase.py)

After this finishes, the LLM does the MANUAL Zillow + Apartments gather (MANUAL_SOURCES.md)
before vetting, so those listings join the same vet -> dedup -> sync flow.

Step 6 fetches the free external facts (DRE / ownership / duplicate siblings /
cached market range) into data/research/<id>.json for the vetting subagents to
cross-check. Market buckets with no cached range are printed so the orchestrator
can fill them (one web lookup per area-group via market_comps.py set).

Step 0 ALWAYS pulls the remote first and reconciles it onto local state, so a fresh
checkout (or a machine that lost the gitignored `data/listings.db`) resumes WITHOUT
re-vetting everything, and step 7 never deletes cloud rows that are merely missing
locally. Missing ids are INSERT OR IGNORE'd; rows that already exist locally are
reconciled against the cloud (COALESCE per column, status never downgraded,
`fit_score` untouched) so a remote-only change (e.g. contacted/interested from
another machine) lands here without clobbering local-only work.

Step 7 mirrors the current local DB up to the cloud so the public dashboard
reflects prunes/dedup right away; re-run it after vetting so new scores publish.
It then prints how many NEW listings need vetting. Vetting itself needs Claude's
vision (subagents), so it is NOT done here — see the "Refresh" section of
CLAUDE.md for the full cycle (vet -> apply_verdicts -> dedup -> notify -> purge).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*a, **k):  # noqa: D401 - optional dependency
        return False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable or "py"
load_dotenv(os.path.join(ROOT, ".env"))

# chromerpc, self-contained. When no prebuilt binary is found we clone+build it
# from source into an OS temp dir; this file records what we launched (pid) and
# what to delete (the temp clone) so `--teardown-chromerpc` can stop it and clean
# up after every stage has run. OS-independent (tempfile + git + go build).
CHROMERPC_REPO = "https://github.com/accretional/chromerpc"
CHROMERPC_STATE = os.path.join(ROOT, "data", ".chromerpc_runtime.json")

PRE_STEPS = [
    ("Hydrate from Supabase", ["scripts/publish/hydrate_from_supabase.py"]),
    ("Craigslist pull (SF)", ["scripts/fetch/fetch_listings.py"]),
    # NO Berkeley / East Bay in the regular refresh — the user searches SAN FRANCISCO ONLY
    # (reconfirmed 2026-09-08). Berkeley is a ONE-OFF, run only when the user explicitly asks;
    # do it by hand with `fetch_listings.py --region eby` + `fetch_zumper.py --region berkeley`
    # and the Berkeley-specific rules. Do not add it back to this list.
    # Zumper: map-API pin-pull ONLY (stubs) — pins-only is the script's only mode now,
    # no flag needed. Detail (ABOUT body + contact) is gathered BY HAND via headful
    # chromerpc afterwards, like Zillow/Apartments — the old inline
    # chromerpc_zumper_detail() call HUNG and truncated coverage. See MANUAL_SOURCES.md.
    ("Zumper pin-pull (SF, stubs only)", ["scripts/fetch/fetch_zumper.py", "--region", "sf"]),
]
# NOTE: Zillow + Apartments.com are NOT scripted, and Zumper DETAIL is now manual too.
# The LLM gathers all three BY HAND through headful chromerpc after this run finishes
# (see MANUAL_SOURCES.md): Zillow/Apartments from scratch, Zumper detail on the stubs
# this pin-pull inserted. Their scrapers were deleted / the Zumper detail step retired —
# bot-walled or hang-prone, and a tiny daily list not worth automating fragilely.
POST_STEPS = [
    ("Detail + photos + gates", ["scripts/fetch/fetch_detail.py", "--all-new"]),
    ("Prune dead links", ["scripts/fetch/check_links.py"]),
    ("Dedupe across sources", ["scripts/vet/dedup.py"]),
    ("Research bundles (DRE/owner/dups/market)", ["scripts/vet/research.py", "--all-new"]),
    ("Publish to Supabase", ["scripts/publish/sync_supabase.py"]),
]


# Non-legacy region profiles (regions/<slug>.yaml, selected by config.yaml
# `active_region` / $HH_REGION) swap the SF pulls for the profile's own CL + Zumper
# search, and add a reverse-geocode step (scripts/fetch/locate.py) so every listing carries
# its REAL town for the area model. The legacy `sf` profile keeps the lists above.
PROFILE_PRE_STEPS = [
    ("Hydrate from Supabase", ["scripts/publish/hydrate_from_supabase.py"]),
    ("Craigslist pull (region profile)", ["scripts/fetch/fetch_listings.py", "--region", "profile"]),
    ("Zumper pin-pull (region profile, stubs only)",
     ["scripts/fetch/fetch_zumper.py", "--region", "profile"]),
]
PROFILE_POST_STEPS = [POST_STEPS[0],
                      ("Locate (reverse-geocode town)", ["scripts/fetch/locate.py", "--all"]),
                      *POST_STEPS[1:]]


def _steps():
    """(pre, post, region_label, watermark_key) for the active region profile."""
    sys.path.insert(0, os.path.join(ROOT, "scripts", "lib"))
    import common  # noqa: E402
    cfg = common.load_config()
    reg = cfg["region"]
    if reg.get("legacy"):
        return PRE_STEPS, POST_STEPS, reg.get("label", "San Francisco"), "last_pull"
    return (PROFILE_PRE_STEPS, PROFILE_POST_STEPS, reg.get("label", reg["slug"]),
            f"last_pull_{reg['slug']}")


def _ts() -> str:
    return time.strftime("%H:%M:%S")


def _hms(secs: float) -> str:
    secs = int(secs)
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return (f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s" if m else f"{s}s")


def run(label, args, idx=None, total=None):
    """Run one pipeline step as a child process, streaming its output live with a
    timestamped banner and an elapsed-time / exit-status footer. Child stdout is
    forced unbuffered (PYTHONUNBUFFERED) so per-listing progress appears in real
    time instead of arriving in one buffered dump at the end."""
    tag = f"[{idx}/{total}] " if idx and total else ""
    print(f"\n{'='*70}\n>> {tag}{label}  (started {_ts()})\n{'='*70}", flush=True)
    t0 = time.time()
    # PYTHONUNBUFFERED: per-listing progress streams live, not one buffered dump.
    # PYTHONUTF8: force UTF-8 stdout in every child. Without it, Windows' default
    # cp1252 console codec raises UnicodeEncodeError the moment a step prints a
    # non-latin glyph (e.g. research.py's ✓/✗ status marks), which previously
    # crashed the research-bundle step mid-run and left listings without bundles.
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
    r = subprocess.run([PY, "-u", *args], cwd=ROOT, env=env)
    dt = _hms(time.time() - t0)
    if r.returncode != 0:
        print(f"  ! step '{label}' exited {r.returncode} after {dt}", file=sys.stderr, flush=True)
    else:
        print(f"-- done: {label}  ({dt}, exit 0)", flush=True)


def _port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _find_chromerpc_bin() -> str | None:
    cand = [os.getenv("CHROMERPC_BIN"),
            os.path.join(ROOT, "chromerpc", "bin", "chromerpc.exe"),
            os.path.join(ROOT, "chromerpc", "bin", "chromerpc"),
            os.path.join(os.getenv("LOCALAPPDATA", ""), "Temp", "househunt-chromerpc",
                         "bin", "chromerpc.exe")]
    return next((c for c in cand if c and os.path.exists(c)), None)


def _find_chrome_bin() -> str | None:
    # CHROME_BIN in .env wins; otherwise PATH, then each OS's standard install location
    # (built from environment variables, never a hard-coded drive or user folder).
    win = [os.path.join(os.environ[v], "Google", "Chrome", "Application", "chrome.exe")
           for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(v)]
    mac = [os.path.join(os.sep, "Applications", f"{n}.app", "Contents", "MacOS", n)
           for n in ("Google Chrome", "Chromium")]
    cand = [os.getenv("CHROME_BIN"),
            shutil.which("google-chrome"), shutil.which("google-chrome-stable"),
            shutil.which("chromium"), shutil.which("chromium-browser"), shutil.which("chrome"),
            *win, *mac]
    return next((c for c in cand if c and os.path.exists(c)), None)


def _clone_and_build_chromerpc() -> tuple[str, str] | None:
    """Clone chromerpc from GitHub into a fresh OS temp dir and `go build` it.
    Returns (binary_path, temp_dir) on success, or None. OS-independent: uses
    tempfile for the dir, git for the clone, and the Go toolchain for the build
    (GOTOOLCHAIN=auto pulls the exact go.mod version if the local one is older)."""
    git = shutil.which("git")
    go = shutil.which("go")   # Go must be on PATH to build chromerpc from source
    if not git or not go:
        print("[chromerpc] cannot build from source — "
              f"{'git' if not git else 'go'} not found on PATH.", file=sys.stderr)
        return None
    tmp = tempfile.mkdtemp(prefix="househunt-chromerpc-")
    binname = "chromerpc.exe" if os.name == "nt" else "chromerpc"
    binpath = os.path.join(tmp, "bin", binname)
    try:
        print(f"[chromerpc] cloning {CHROMERPC_REPO} -> {tmp}")
        subprocess.run([git, "clone", "--depth", "1", CHROMERPC_REPO, tmp],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                       timeout=300)
        print("[chromerpc] building (go build ./cmd/chromerpc) — first build downloads modules…")
        subprocess.run([go, "build", "-o", os.path.join("bin", binname), "./cmd/chromerpc"],
                       cwd=tmp, check=True, timeout=900,
                       env={**os.environ, "GOTOOLCHAIN": "auto", "CGO_ENABLED": "0"})
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        print(f"[chromerpc] clone/build failed: {e}", file=sys.stderr)
        shutil.rmtree(tmp, ignore_errors=True)
        return None
    if not os.path.exists(binpath):
        print("[chromerpc] build produced no binary.", file=sys.stderr)
        shutil.rmtree(tmp, ignore_errors=True)
        return None
    return binpath, tmp


def _launch_chromerpc(binp: str, port: int, tmpdir: str | None) -> bool:
    """Launch a headful chromerpc detached and record runtime state (pid + the
    temp clone to delete) so teardown_chromerpc() can stop + clean up later."""
    chrome = _find_chrome_bin()
    cmd = [binp, "-addr", f":{port}", "-headless=false"]
    if chrome:
        cmd += ["-chrome", chrome]
    print(f"[chromerpc] launching headful: {' '.join(cmd)}")
    try:
        if os.name == "nt":
            proc = subprocess.Popen(
                cmd, cwd=os.path.dirname(os.path.dirname(binp)) or ROOT,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        else:
            proc = subprocess.Popen(
                cmd, cwd=ROOT, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:
        print(f"[chromerpc] launch failed: {e}", file=sys.stderr)
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return False
    # Record what we own so a later --teardown-chromerpc can stop it + delete the clone.
    try:
        os.makedirs(os.path.dirname(CHROMERPC_STATE), exist_ok=True)
        with open(CHROMERPC_STATE, "w") as f:
            json.dump({"pid": proc.pid, "tmpdir": tmpdir, "port": port}, f)
    except OSError as e:
        print(f"[chromerpc] could not write runtime state: {e}", file=sys.stderr)
    for _ in range(20):
        time.sleep(1)
        if _port_open("127.0.0.1", port):
            print(f"[chromerpc] up on :{port} (pid {proc.pid})")
            time.sleep(2)  # let Chrome attach
            return True
    print("[chromerpc] did not come up in time.", file=sys.stderr)
    return False


def _chromerpc_port() -> int:
    """Port for our chromerpc. CHROMERPC_ADDR (e.g. localhost:50071) lets a run drive
    its OWN private instance so parallel agents don't share one browser; else :50051."""
    addr = os.getenv("CHROMERPC_ADDR", "")
    if ":" in addr:
        try:
            return int(addr.rsplit(":", 1)[1])
        except ValueError:
            pass
    return 50051


def ensure_chromerpc(port: int | None = None) -> bool:
    """Make sure a HEADFUL chromerpc is listening on :port (Zumper/Zillow/Apartments
    + CL-contact all need it; Zillow & Apartments are bot-walled against headless).

    Resolution order: (1) already up -> reuse; (2) a prebuilt binary (env
    CHROMERPC_BIN or a repo-local bin/) -> launch it; (3) otherwise clone+build
    chromerpc from source into an OS temp dir and launch that (fully self-
    contained, no prior install). What we launch is recorded so
    teardown_chromerpc() can stop it and delete the temp clone after every stage.
    Returns True if reachable."""
    if port is None:
        port = _chromerpc_port()
    if _port_open("127.0.0.1", port):
        print(f"[chromerpc] already up on :{port}")
        return True
    binp = _find_chromerpc_bin()
    if binp:
        return _launch_chromerpc(binp, port, tmpdir=None)
    print("[chromerpc] no prebuilt binary found — cloning + building from source.")
    built = _clone_and_build_chromerpc()
    if not built:
        print("[chromerpc] could not obtain a binary — Zumper detail, the CL contact "
              "fetch, and the manual Zillow/Apartments gather all need it.", file=sys.stderr)
        return False
    binpath, tmpdir = built
    return _launch_chromerpc(binpath, port, tmpdir=tmpdir)


def teardown_chromerpc() -> None:
    """Stop the chromerpc WE launched and delete the temp clone we built. Reads the
    runtime-state file written at launch. OS-independent: process-group kill on
    POSIX, taskkill /T on Windows. A no-op if we never launched one."""
    try:
        with open(CHROMERPC_STATE) as f:
            state = json.load(f)
    except (OSError, ValueError):
        print("[chromerpc] no runtime state — nothing to tear down.")
        return
    pid, tmpdir = state.get("pid"), state.get("tmpdir")
    if pid:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                # start_new_session made the child its own process-group leader.
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            print(f"[chromerpc] stopped pid {pid}.")
        except (ProcessLookupError, PermissionError, OSError) as e:
            print(f"[chromerpc] process {pid} already gone ({e}).")
    if tmpdir and os.path.isdir(tmpdir):
        shutil.rmtree(tmpdir, ignore_errors=True)
        print(f"[chromerpc] deleted temp clone {tmpdir}.")
    try:
        os.remove(CHROMERPC_STATE)
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser(description="Incremental refresh of the pipeline "
                                 "(Craigslist + Zumper; Zillow/Apartments are manual).")
    ap.add_argument("--no-browser", action="store_true",
                    help="don't auto-launch chromerpc (assume it's already running)")
    ap.add_argument("--teardown-chromerpc", action="store_true",
                    help="stop the chromerpc we launched + delete its temp clone, then exit. "
                         "Run this AFTER all stages finish (it's a no-op if we didn't launch one).")
    args = ap.parse_args()

    if args.teardown_chromerpc:
        teardown_chromerpc()
        return

    # Headful chromerpc backs Zumper detail, the CL contact fetch, and the LLM's
    # MANUAL Zillow/Apartments gather (all bot-walled against headless). Bring it up
    # before the pulls. When no prebuilt binary exists it is cloned + built from
    # source into an OS temp dir; tear it down at the very end with --teardown-chromerpc.
    run_t0 = time.time()
    pre_steps, post_steps, region_label, wm_key = _steps()
    total = len(pre_steps) + len(post_steps)
    print(f"{'#'*70}\n# REFRESH START {time.strftime('%Y-%m-%d %H:%M:%S')} "
          f"— region: {region_label} — {total} steps (Craigslist + Zumper; "
          f"Zillow/Apartments are manual)\n{'#'*70}",
          flush=True)

    if not args.no_browser:
        print(f"\n>> [0] chromerpc bring-up  (started {_ts()})", flush=True)
        ensure_chromerpc()

    step = 0
    for label, a in pre_steps:
        step += 1
        run(label, a, step, total)

    sys.path.insert(0, os.path.join(ROOT, "scripts", "lib"))
    import db  # noqa: E402
    for label, a in post_steps:
        step += 1
        run(label, a, step, total)

    conn = db.connect()
    to_vet = conn.execute(
        "SELECT count(*) c FROM listings WHERE status='new' AND detail_fetched_at IS NOT NULL"
    ).fetchone()["c"]
    last = db.get_meta(conn, wm_key)
    conn.close()

    print(f"\n{'='*70}\nREFRESH COMPLETE (Craigslist + Zumper) — last pull {last}")
    print(f"Total wall time: {_hms(time.time() - run_t0)} across {total} steps.")
    print(f"{to_vet} new listing(s) awaiting vetting.")
    print("MANUAL STEP: now gather today's Zillow + Apartments.com listings BY HAND "
          "via headful chromerpc — NO scripts. See MANUAL_SOURCES.md. (chromerpc is "
          "up; run scripts/refresh.py --teardown-chromerpc when ALL stages are done.)")
    if to_vet:
        print("Next (Claude): (1) fill any market buckets research.py flagged "
              "(market_comps.py set …); (2) re-run research.py --all-new so ranges "
              "attach; (3) vet via subagents reading post + photos + "
              "data/research/<id>.json (Stage 1 + Stage 2) -> py scripts/vet/apply_verdicts.py "
              "-> py scripts/vet/dedup.py -> py scripts/publish/purge_db.py --execute "
              "-> py scripts/publish/sync_supabase.py "
              "-> py scripts/publish/notify.py --best -> py scripts/publish/purge_images.py --all")
    else:
        print("Nothing new to vet. Cloud + dashboard are up to date.")


if __name__ == "__main__":
    main()
