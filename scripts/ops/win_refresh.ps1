# Unattended house-hunting refresh (Jersey City profile) — Windows Task Scheduler.
# Registered by scripts/ops/install_task.ps1: runs at every LOG-ON (machine turned on) and every
# 4 HOURS while the session stays up (user, 2026-12-01). Nothing here needs the user.
#
# 1) scripts/refresh.py — deterministic, incremental fetch (Craigslist + Zumper pins, detail,
#    gates, dedup, research bundles, sync); launches HEADFUL chromerpc on :50051 and leaves it up.
# 2) A fresh, stateless headless `claude -p` session for the judgment + by-hand-browser stages:
#    Zillow + Apartments.com + StreetEasy gather and Zumper detail (BROWSER = MANUAL, ALWAYS: one chromerpc
#    action at a time, screenshots, no scraper scripts), subagent vetting, CL scam flagging, purge,
#    sync, and the ONE best-of-run Telegram message (notify.py --best --quiet-if-empty: sent only
#    when the run found a qualifying unit). NO emails (outreach is on hold).
#
# MUST run in an interactive (logged-on) session: the bot-walled sites need a desktop for headful
# Chrome. The pipeline is incremental + idempotent, so a skipped run is caught up by the next one.

$ErrorActionPreference = 'Continue'
$PROJECT = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path   # repo root, wherever it's cloned
$LOG     = Join-Path $PROJECT 'data\refresh_cron.log'
$STAMP   = Join-Path $PROJECT 'data\refresh_cron.last'
$LOCK    = Join-Path $PROJECT 'data\refresh_cron.lock'
$env:PATH = "$env:USERPROFILE\.local\bin;$env:APPDATA\npm;$env:PATH"   # claude CLI; py launcher is global
$env:PYTHONIOENCODING = 'utf-8'
Set-Location $PROJECT
function ts { (Get-Date).ToString('yyyy-MM-dd HH:mm:ss') }

# Skip when another run is going, or one started under 90 minutes ago (e.g. a log-on right after
# a scheduled run). A lock older than 4 hours is stale (crashed run) and is ignored.
if ((Test-Path $LOCK) -and ((Get-Date) - (Get-Item $LOCK).LastWriteTime).TotalHours -lt 4) {
    # The lock holds the owning PowerShell PID. A run that was killed outright never reaches its
    # `finally`, so its lock survives: only honour the lock while that process is still alive.
    $owner = (Get-Content $LOCK -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($owner -and (Get-Process -Id ([int]$owner) -ErrorAction SilentlyContinue)) {
        "$(ts)  skip: another run holds the lock (pid $owner)" | Out-File -Append -Encoding utf8 $LOG; exit 0
    }
    "$(ts)  stale lock from pid $owner (process gone) - taking over" | Out-File -Append -Encoding utf8 $LOG
    py scripts/refresh.py --teardown-chromerpc *>&1 | Out-File -Append -Encoding utf8 $LOG
}
if ((Test-Path $STAMP) -and ((Get-Date) - (Get-Item $STAMP).LastWriteTime).TotalMinutes -lt 90) {
    "$(ts)  skip: last run started under 90 min ago" | Out-File -Append -Encoding utf8 $LOG; exit 0
}
Set-Content -Path $LOCK -Value $PID
Set-Content -Path $STAMP -Value (ts)

try {
"$(ts)  ===== scheduled refresh START =====" | Out-File -Append -Encoding utf8 $LOG
"$(ts)  running scripts/refresh.py ..." | Out-File -Append -Encoding utf8 $LOG
py scripts/refresh.py *>&1 | Out-File -Append -Encoding utf8 $LOG

$PROMPT = @'
You are running UNATTENDED (scheduled, headless, stateless) for the Jersey City house-hunting refresh. Nobody is watching: never ask questions, never wait for input. scripts/refresh.py has ALREADY RUN: Craigslist + Zumper pulls, detail/photos/gates, dedup, research bundles and a first sync are done; Zumper rows are STUBS (description NULL); headful chromerpc is UP on :50051. Work SYNCHRONOUSLY: no run_in_background, never end your turn waiting for a notification (Agent subagents for vetting are fine; wait for them). Read and obey CLAUDE.md (esp. "BROWSER = MANUAL, ALWAYS"), MANUAL_SOURCES.md, THUMB_RULES.md and data/_vet_brief.md. Hard limits: NO emails, NO outreach, NO Craigslist contact reveal / reply-button clicks, NO git commits/pushes, NO dashboard/code edits, never print or send secrets from .env. Telegram ONLY via the notify.py command below.

The previous run's start-of-fetch watermark is what refresh.py just replaced; read the CURRENT value with: py -c "import sys; sys.path.insert(0,'scripts/lib'); import db; c=db.connect(); print(db.get_meta(c,'last_pull_jersey_city'))" and the prior run's time from data/refresh_cron.log. Read the manual sources back to the PREVIOUS run's start (if unsure, the last 24 hours).

STAGE 1 — MANUAL GATHER (Zillow, Apartments.com, StreetEasy, Zumper detail), BY HAND (one chromerpc action per `py -c` call; `sys.path.insert(0,'scripts/fetch'); import _paths; import fetch_cl_contacts as F`; F.navigate / F.scroll / F.human_click / F.type_text / F.screenshot (then Read the image) / F._qs F._qsa F._outer F._center for READ-ONLY DOM; NEVER page JS, NEVER DOM clicks, NEVER a saved scraper script or a loop over listings). Scope (profile regions/jersey_city.yaml): whole 1BR <= $2,500, 2BR or 3BR with 2+ baths <= $5,000, within 0.8 mi of a Midtown PATH (geo.beyond_path_range), posted <= 30 days, skip ids already in the DB or blocklist (db.listing_exists / db.is_blocked).
 1a) Zillow: search URL https://www.zillow.com/homes/for_rent/?searchQueryState=<json> with mapBounds {west:-74.083,east:-74.009,south:40.704,north:40.750}, filterState {fr:true, fsba/fsbo/nc/cmsn/auc/fore:false, sort:"days", mp:{max:5000}}, isListVisible/isMapVisible true, pagination currentPage N. Read results from script#__NEXT_DATA__ (props.pageProps.searchPageState.cat1.searchResults.listResults; hdpData.homeInfo.daysOnZillow). Page until cards are older than the previous run. Open each in-scope new card (one per call): its __NEXT_DATA__ componentProps.gdpClientCache -> property (description, photos, beds, baths, lat/lng, rentZestimate, priceHistory, resoFacts laundry/levels/basement -> append as "[Zillow facts] ..." to the description), or for building pages initialReduxState.gdp.building (units, floorPlans). Drop ghost listings (off market / removed / rented). Insert keeps: db.insert_stub then db.update_detail(source='zillow', lat, lng, address, description, image_urls JSON, source_extra JSON), download photos with fetch_detail.download_images(common.session(cfg), pid, urls), id = 'zl'+zpid; conn.commit().
 1b) Apartments.com: warm up on https://www.apartments.com/ then open https://www.apartments.com/jersey-city-nj/1-to-3-bedrooms-under-5000/ and click the "New (N)" map pill (button.map-pill-new) by hand; read every page of that New set (article.placard: data-listingid, a.property-link href, data-listing-share-lines = [.., .., street, city, .., beds, baths, price]); then the same for hoboken-nj. Geocode in-scope new ones (fetch_detail.geocode), open each in-scope property page by hand, read the rentals JSON + descriptionSection + amenities ("[Apartments.com amenities] ..."), screenshot the gallery (the CDN refuses scripted photo downloads: save the gallery screenshots into data/images/<id>/), insert as source='apartments', id='ap'+listingid, photo URLs size code /112/.
 1c) Zumper detail: for every source='zumper' row with description IS NULL, navigate by hand to its URL, wait out the "Client Challenge", scroll-load, screenshot, read the ABOUT body / posted age / contact / amenities with fetch_zumper's extract_description, _about_from_text, _age_to_iso, _contact_from_text, and db.update_detail it (building pages without an ABOUT body: store the page text). conn.commit().
 1d) StreetEasy (recipe: MANUAL_SOURCES.md "StreetEasy") — RATE-LIMITED (user 2026-12-02: a run hit StreetEasy's "Press & Hold" bot check). FIRST run `py scripts/fetch/streeteasy_budget.py start`: if it prints SKIP, do NO StreetEasy this run (say so in the summary). If GO: before EVERY StreetEasy page load (warm-up, search page, detail page) run `py scripts/fetch/streeteasy_budget.py load` in its own call and navigate ONLY if it prints OK (it waits out the 45 s gap itself; exit 1 = budget spent, stop StreetEasy). Order: warm up on https://streeteasy.com/ (click "Got it" on the total-monthly-price modal by hand), then PAGE 1 ONLY (never &page=2+) of the four searches in regions/jersey_city.yaml manual_sources.streeteasy, 2+bd searches first. Per page read script[type="application/ld+json"] (url, name, beds/baths, address, geo, photo keys) joined by URL with the card price ([data-testid="listing-card"]). Gate locally: scope, geo.beyond_path_range, absolute avoid, already in DB (same address+unit+price as an existing row, or a shared /fp/<hash> photo key with a Zillow row), db.listing_exists / db.is_blocked. StreetEasy NJ pins/labels can be wrong: geocode the street address (fetch_detail.geocode) and look before trusting a pin that disagrees by > 0.3 mi. NO 30-day limit for StreetEasy (user 2026-12-01: add every matching unit however long listed). Prefer the search-page JSON-LD + card text for keeps (beds/baths/sqft/coords/photos/price/brokerage are all there); open a detail page only for a new in-scope unit whose card is not enough, and only while the budget says OK. Detail page: read the flight payload (rentalId, daysOnMarket/onMarketAt (record it, do NOT drop old ones), description chunk, listedBy name/phone, brokerage, amenities, media.photos keys). If ANY StreetEasy page shows "Press & Hold" / "Access to this page has been denied" / a captcha: run `py scripts/fetch/streeteasy_budget.py blocked`, STOP StreetEasy for this run, do NOT retry or wait-and-retry, never try to solve it. Insert keeps: id 'se'+rentalId (or se_<building>_<unit> when only the card was read), source='streeteasy', photos https://photos.zillowstatic.com/fp/<key>-se_extra_large_1500_800.jpg via fetch_detail.download_images, description + "[StreetEasy facts] ...", contact_name/phone, conn.commit(); then py scripts/fetch/locate.py <new se ids>.
 1e) Managed buildings (user 2026-12-05; recipe: MANUAL_SOURCES.md "Managed buildings") — ONCE A DAY: read meta 'last_buildings_check' (db.get_meta); if it is under 24 h old, skip this step (say so in the summary). Otherwise, for each building in regions/jersey_city.yaml manual_sources.managed_buildings, one per call with a 20-40 s pause between them: navigate to its url by hand, scroll the "Pricing & Floor Plans" section, screenshot, and read the page text: plan headers "$<price> <N> Beds <M> Baths <sqft> Sq Ft" and unit rows "Unit <no> price $<price> square feet <sqft> availability <date>" (plans marked "Call for Rent" / "Not Available" have no available unit — ignore them). For every AVAILABLE unit in scope (2+bd with 2+ba <= $5,000, or 1BR <= $2,500), skip it if the DB already has the same building street + unit number from any source, or the id is blocklisted; else insert it: id 'ap'+<listingid from the url>+'_'+<unit no, lower-case, non-alphanumerics -> '-'>, source='apartments', title '<building> #<unit>', address '<street> #<unit>, <city>', building_name, geocoded lat/lng, beds/baths/sqft/price, description = the plan + unit facts + the page's descriptionSection + "[Apartments.com amenities] ...", url = the building page; save the gallery screenshot into data/images/<id>/ for vetting. Also: any existing source='apartments' row whose id starts with that building's 'ap<listingid>_' and whose unit is no longer listed -> db.set_status(conn, id, 'removed') with reject_reason 'no longer listed on the building page'; and for each of its rows whose unit IS still listed, re-confirm it: UPDATE listings SET first_seen_at=<db.now()> (so check_links' 30-day age-out does not drop a unit that is still available) and update the price if it changed. During 1b, a managed-building card in the New set (studio/1-bed "from" prices, not a single unit) that is within 0.8 mi of a Midtown PATH and NOT yet in managed_buildings: append it to that YAML list (name, url, address — the ONLY file edit allowed) and check it in this step. When done, db.set_meta(conn,'last_buildings_check', db.now()); conn.commit().
 Then: py scripts/fetch/locate.py ; py scripts/vet/dedup.py ; py scripts/vet/research.py --all-new
 If a site walls you (captcha/blank), screenshot, try once more slowly, otherwise skip that site this run and say so in the final summary. If chromerpc dies: cd scripts && py -c "import refresh; refresh.ensure_chromerpc()".

STAGE 2 — VET: py scripts/vet/batches.py; spawn parallel general-purpose subagents (~5 ids each). Each subagent: read data/_vet_brief.md (and the CLAUDE.md sections it names), then per id `py scripts/lib/db.py show <id>`, EVERY photo in data/images/<id>/, data/research/<id>.json; write a JSON array of verdicts (with id, disposition, reject_reason, category, enrich, unit_tags, trust_reason/match_reason below 80) to data/_verdicts_w_<tag>.json; no DB writes, no browser, no messages. Then py scripts/vet/apply_verdicts.py, move the batch files into data/_verdicts_applied/, py scripts/vet/dedup.py, py scripts/vet/match_reasons.py.

STAGE 3 — CL SCAMS, BY HAND: for each Craigslist row confirmed likely-scam this run, flag it on Craigslist by hand (CLAUDE.md step 4a: div.flag[role=button], never div.banish; verify div.unflag appears). Then py scripts/publish/purge_db.py --execute.

DO NOT do the Craigslist contact reveal (CLAUDE.md step 4c) or click any reply button: outreach is on hold, so this OVERRIDES CLAUDE.md for scheduled runs.

STAGE 4 — PUBLISH + TELEGRAM: py scripts/publish/sync_supabase.py ; then py scripts/publish/notify.py --best --quiet-if-empty (sends ONE message only if this run found a 2+bd/2+ba unit at or under $3,800 in a good coastline-side area; otherwise it sends nothing; nothing otherwise — do NOT send any other Telegram message). Then py scripts/publish/purge_images.py --all and py scripts/refresh.py --teardown-chromerpc.

End with a short plain-text summary: counts per source, kept/rejected, what was sent, anything skipped and why.
'@

"$(ts)  invoking headless claude ..." | Out-File -Append -Encoding utf8 $LOG
& claude --dangerously-skip-permissions -p $PROMPT *>&1 | Out-File -Append -Encoding utf8 $LOG
"$(ts)  claude exited ($LASTEXITCODE)" | Out-File -Append -Encoding utf8 $LOG
}
finally {
    # Safety net: chromerpc down even if the agent didn't tear it down; release the lock.
    py scripts/refresh.py --teardown-chromerpc *>&1 | Out-File -Append -Encoding utf8 $LOG
    Remove-Item -Force $LOCK -ErrorAction SilentlyContinue
    "$(ts)  ===== scheduled refresh END =====`n" | Out-File -Append -Encoding utf8 $LOG
}
