# Zillow + Apartments.com + StreetEasy + Zumper detail — gather BY HAND (no scripts, ever)

> Read this with CLAUDE.md (**BROWSER = MANUAL, ALWAYS** + the vetting rubric) and
> THUMB_RULES.md. **Every browser interaction with a listing site is manual.** Only the
> Craigslist search-list pull and the Zumper **map-API** pull (`fetch_zumper.py
> --region sf`, stubs only) are scripted (they hit plain HTTP endpoints, no browser).
> Everything that touches a rendered page — **Zillow, Apartments.com, StreetEasy, the Zumper
> detail/body page, the Craigslist reply-contact reveal, and Craigslist Stage-3
> flagging** — is driven BY HAND by the LLM, right after `refresh.py` finishes and
> before/around vetting. Zumper's old inline `chromerpc_zumper_detail()` auto-driver
> kept HANGING and truncating coverage, so it was retired in favor of this by-hand pass.

## THE RULE (non-negotiable)
**There is NO scraper for Zillow, Apartments, Zumper detail pages, or CL contacts, and
there never will be. Do not write one, do not restore the deleted ones, do not spawn a
subagent to do it. You — the LLM in the main loop — open the pages yourself, screenshot
every step, and drive the browser one chromerpc action at a time.** The building-block
primitives live in `scripts/fetch/fetch_cl_contacts.py` (a primitives-ONLY module — no
`main`, no CLI, no loop); you compose them by hand, never in a batch.

Why this is a hard rule, not a preference:
- Both sites are bot-walled (Zillow = PerimeterX, Apartments = Akamai). A scraper
  has to either run JS (instantly detected → walled) or fake human input, and the
  moment the page markup changes the scraper silently breaks or starts lying. The
  old `fetch_zillow_cr.py` did exactly this and **broke** (it kept a `Runtime.Evaluate`
  JS call that the JS-free refactor removed → crashed every run).
- The honest signal is tiny. Filtered to **≤ price cap + last 24h**, each site
  returns only a **handful of new posts per day** (often 0–4). That is faster and
  more reliable to read by hand than to maintain a scraper for. It costs nothing
  (your own time in the browser), so there is no efficiency argument for a script.
- You have *better judgment than any scraper*: you can see a stolen-MLS watermark,
  a "150 sqft" room mislabeled "1 bed", or an avoid-area block, in one screenshot.

If you ever feel the urge to "just write a quick helper to parse the cards" — don't.
Read them by hand. A missed listing is cheap; a brittle scraper that fakes coverage
is not.

## What you MAY use (and may not)
- **Drive the LOCAL headful chromerpc** (`refresh.py` already launched it on :50051;
  if it's down, see "chromerpc" below). Headful is mandatory — headless is walled.
- **Interact ONLY through chromerpc's input gRPC** (the "trigger actions"): real
  mouse moves/clicks along human Bézier paths, real wheel/scroll gestures, real
  keystrokes. The low-level primitives already exist in `scripts/fetch/fetch_cl_contacts.py`
  (`navigate`, `human_click`, `_mouse`, `_call`, plus the DOM read helpers
  `_qs/_qsa/_outer/_center`). **Reuse those primitives as building blocks** — that is
  not "a scraper", it's you issuing one browser action at a time. Compose the
  sequence yourself, watching each result.
- **Use the CDP DOM domain ONLY to READ** — to find an element's click coordinates
  (`GetBoxModel`/`_center`) and to extract text/links/prices (`QuerySelectorAll`,
  `GetOuterHTML`). **Never use the DOM to interact** (no DOM clicks, no focus, no
  dispatching synthetic events) and **NEVER `Runtime.Evaluate` / inject JS** — that is
  what trips the bot walls. Drive like a human; read with the DOM, interact with input.
- **Screenshot constantly** (`CaptureScreenshot`). After every navigate / filter
  click / scroll, take a screenshot and actually look at it to decide the next move.
  Don't fly blind off the DOM alone.
- Go **slow and human**: warm up with a scroll, wait for loads (sleep a few seconds),
  scroll the listing into view, pause between actions. You are imitating a person
  browsing, not a bot hammering.

## The workflow (per site, per region)
**Which searches:** the active region profile's `manual_sources` URLs
(`regions/<slug>.yaml`; for the legacy `sf` profile: SF, + Berkeley only when asked).
The price cap is the profile's `max_price`. **A new region's FIRST run has no 24h
cutoff** — walk every current result (all pages), not just the newest; afterwards
the usual newest-first stop applies. After inserting keeps by hand, run
`python3 scripts/fetch/locate.py <ids>` so each row gets its real town for the area model.
1. **Navigate** to the search, **warm up** (a human wheel-scroll or two), screenshot.
2. **Set the price filter** to the cap (config `max_price`, currently $2000) by
   clicking the filter UI (or, fine, a price-capped search URL). Screenshot to confirm.
3. **Show newly added first, then read back only to the last pull (user, 2026-11-30).**
   - **Zillow:** sort Newest (`sort: days` in the search state). Cards carry "N hours
     ago / Updated yesterday / 1 day ago" — read page by page and **STOP once cards pass
     the prior run's start-of-fetch watermark** (`last_pull_<region>` in the meta table).
   - **Apartments.com:** click the **"New (N)" pill** on the map (`button.map-pill-new`,
     bottom-left; the page heading switches to "Newest … N Rentals Available"). That is
     the site's own newly-added set — read every page of it and skip unit ids already
     seen in earlier runs. Do NOT walk the full result set with "Sort → Last Updated":
     that sort is by last *touch* (managed buildings re-update daily and sit on top), it
     is not monotonic, and cards have no date, so it gives no point to stop at
     (11-30 run: never-seen cards were spread across all 18 pages).
4. **Read each in-scope card's** link + price + beds/baths + type off the DOM.
5. **Open each in-scope listing slowly**: navigate to it, wait, scroll down with a
   scroll *gesture* (see gotcha below), screenshot the photos, and read the DOM for
   price / beds / baths / sqft / address / **description** / photos / contact.
6. **Vet inline** with the CLAUDE.md rubric (look at the photos for real; catch
   shared rooms, stolen-MLS clones, kitchenette-only studios, short-term sublets).
   Drop obvious junk; for keeps, write the canonical display fields yourself.
7. **Add keeps to the DB by hand**, then they ride the normal flow. Use
   `scripts/lib/db.py` helpers from a short `python3 -c` (NOT a saved script):
   `insert_stub` → `update_detail` (set `source='zillow'`/`'apartments'`, beds/baths/
   sqft, address, **real lat/lng read off the page**, `image_urls` JSON, description)
   → `save_verdict` (scores + summary) → `set-status … vetted` → `mark_notified`.
   The area model classifies `avoid/caution/ok` from your coords at sync time, so get
   the coords right (read Zillow's embedded `"latitude"/"longitude"`, don't guess).
8. Then `scripts/publish/sync_supabase.py` so they publish, and fold them into the same
   vetting digest / Stage-2 as everything else.

## Craigslist contact reveal + Stage-3 flagging — BY HAND
These are covered in CLAUDE.md (Refresh steps 4a + 4c) and use the same primitives and
the same one-step-at-a-time, screenshot-every-step, ONE-pass-per-listing discipline. CL
throttles repeated reply requests per IP, so if a reveal doesn't resolve, stop and retry
on a later run — never loop.

## Site facts → unit tags (user, 2026-11-30)
Every hand-gathered listing also saves the SITE's own amenity facts next to its body, so
the vetting agent can set `unit_tags` (see `data/_vet_brief.md`) from what the site offers as
well as the description: Zillow → `resoFacts` (laundryFeatures, appliances, bathroomsFull/Half,
levels, basement, interiorFeatures, at-a-glance facts) appended as `[Zillow facts] …`;
Apartments.com → the "Home Details" / amenities block appended as `[Apartments.com amenities] …`;
Zumper → the AMENITIES list appended as `[Zumper amenities] …`. Craigslist's attribute tags
("w/d in unit", "laundry in bldg") are already in `source_extra.raw.raw_attrs`.

## Recency reality
- **Zillow** cards show "Updated today / N hours ago / Updated yesterday / N days ago".
  `homedetails/...` pages have a real **description** (lazy-loaded — scroll to load it,
  then read it from the DOM). **Unclaimed building pages** (`/apartments/...`, `/b/...`)
  are sparse: address + a fact or two, often no description — record what's there and
  move on.
- **Apartments.com** lists managed buildings and has **no reliable per-card timestamp**;
  use the **"New (N)" map pill** for newly-added units (step 3 above); "Last Updated" sort
  is NOT a substitute. **The `?sk=newest` (or any URL sort param) is
  IGNORED — the page silently stays on "Default" (Best Match).** You MUST set it in the
  UI: click the sort button (`#sortSearchIcon`, top-right), then in `ul.sortMenu` click the
  `li.searchResultSortOption` whose text is **"Last Updated"** (options: Default, Rent low→high,
  Rent high→low, Video, Virtual Tour, Last Updated). Confirm the card ORDER changed (the
  visible "Sort" label text in the DOM is unreliable — judge by the reordered cards).
  Because cards carry no date, open the top few and read the detail page (open-house dates
  in the body, or "Available <date>") to judge whether a listing is genuinely new-in-window;
  managed buildings re-"update" constantly, so newest-by-update ≠ newly-posted. Its cheap inventory is mostly **rooms**
  (labeled "Room for Rent" — drop them) and **student by-the-bed co-living** (RUMI,
  TripaLink, Berkeley Group, Ace, Wesley House, etc. — per-bed prices = shared, drop)
  and **Tenderloin/SRO** studios (avoid area). Expect **few or zero keeps**. That's fine.

## Availability re-check — every refresh (Zillow + Apartments.com, BY HAND)
Bot-walled sources can't be checked by a script, so each refresh walks every ACTIVE
Zillow / Apartments.com row (status not rejected/removed) one page at a time: navigate
→ wait → screenshot → read. Mark it `removed` (with a reject_reason) when the page is
Off market, "no longer available", rented, or a home-value page instead of a rental
(Zillow keeps ghost listings up after the unit is gone). For building rows, removed
only when no in-scope unit is listed any more. Craigslist (`check_links.py`) and
Zumper (missing from the live map pins, in `fetch_zumper.py`) are checked by script.

**PAUSED (user, 2026-11-29):** don't re-check existing Zillow / Apartments.com rows on
any run until the user asks for it again. Keep gathering NEW listings from both sites.

## Zumper detail — list via API, detail BY HAND (bounded, never hangs)
Zumper is not bot-walled at the LIST level — its map API is reliable — so unlike
Zillow/Apartments we DO use a script for the list, but ONLY the list. `refresh.py`
runs `fetch_zumper.py --region sf`, which inserts `source='zumper'`
**stubs** (coords, price, url, photos, raw map fields) and leaves `description` NULL.
Your job: fill each stub's DETAIL by hand.

1. **Find the stubs to detail:** the new Zumper rows are `source='zumper'` AND
   `status='new'` AND `description IS NULL`. (You can also re-pull the list yourself:
   `import fetch_zumper as Z; s=Z.zsession(); out=[]; Z.collect(s,
   {"maxLat":37.82,"minLat":37.702,"maxLng":-122.355,"minLng":-122.52}, 100,0,out,set(),
   url="san-francisco-ca")` → filter `price<=cap`, `not db.listing_exists`,
   `not db.is_blocked`.)
2. **Detail each ONE by hand via chromerpc — BOUNDED so it can't hang:**
   `g.nav(url)`, then a bounded wait loop (≤6× `time.sleep(2.5)` reading
   `g.outer_root()` until `"Client Challenge"` is gone and `len(html)>5000` — the JS
   challenge clears in a real headful browser), then 2-3 `g.scroll(y=-800)` gestures to
   lazy-load the ABOUT + photos, then read the body with
   `fetch_zumper.extract_description(html)` (pulls the `ld+json` description) and collect
   `zumpercdn` photo urls. Screenshot each. NEVER loop unbounded (that was the old hang).
3. **Zumper page TYPES differ.** `/apartment-buildings/p<id>/...` is an ILS
   multi-unit BUILDING page with NO per-unit description body — the "property
   overview"/"About" widgets stay stuck on "One sec, gathering the property
   overview…" no matter how you scroll (they never hydrate to real text). What you
   CAN read is real and sufficient: the H1 name, street address + neighborhood, the
   manager (e.g. "Bayview Property Managers"), the rent RANGE + bed range (e.g.
   "Studios–2, 1 bath, $1,750–$2,500"), "Updated N ago", and the photos — record
   those, mark it a professionally-managed building (not a shared room), and move
   on; don't burn time forcing the overview to load. `/listings/<id>p/...` is a
   single-unit listing page and DOES have a real About/description body — scroll
   (`F.scroll`) until it renders, then read it. Accept the OneTrust cookie banner
   (`button#onetrust-accept-btn-handler`) and dismiss the "TAKE OUR SURVEY" popup
   before reading either page type.
4. **Vet + write the detail:** a Zumper stub with NO body cannot be safely vetted
   (Zumper tags room-shares as "1 bedroom" — the SHARED-ROOM GATE needs the body). So
   fill `description` (`db.update_detail`) before vetting, or mark it
   `legit_label:"unverified-amateur"` and never send it as a top pick.
5. Reality check: SF Zumper ≤ cap is ~94% the same clone-scam ring we filter elsewhere
   (most are already blocklisted), so genuine new detail work is usually a tiny handful.

## Hard gotchas (learned the hard way — save yourself the rediscovery)
- **Scrolling: `mouseWheel`/`DispatchMouseEvent` does NOT scroll ANY page** — chromerpc's
  Input proto drops the `deltaX/deltaY` fields, so CDP rejects the wheel with
  "'deltaX' and 'deltaY' are expected for mouseWheel event" and nothing moves (the old
  `warmup()` wheel loop was a silent no-op for this reason). **Use `F.scroll(dy)`** —
  the primitive added to `fetch_cl_contacts.py`, which calls
  `cdp.input.InputService/SynthesizeScrollGesture` (`y_distance = -dy`, so `dy>0` scrolls
  DOWN). e.g. `F.scroll(700)` a few times with `time.sleep` between to let lazy sections
  hydrate. `warmup()` now uses it too. Message fields are snake_case
  (`x, y, x_distance, y_distance, x_overscroll, y_overscroll, prevent_fling, speed,
  gesture_source_type`). This is what makes lazy-loaded descriptions appear.
- **Coordinates:** the chromerpc viewport is ~1200×773 at scale 1, so **screenshot
  pixels == click coordinates**. Still prefer locating a button via DOM
  (`_qsa` + match its text in `_outer`, then `_center`) and clicking that center — it
  survives layout shifts. `_center` returns `{cx,cy}`; pass `(cx,cy)` to `human_click`.
- **DB writes need `conn.commit()`** — `db.connect()` opens a plain sqlite3 connection
  with the default isolation level (implicit transaction, NO autocommit). `insert_stub`
  / `update_detail` / `save_verdict` / `set_status` do NOT commit internally, so a
  one-off `py -c "... db.update_detail(...)"` that just exits ROLLS BACK and silently
  loses the write. **Always end a store with `conn.commit()`** (and do all the stores in
  one process, committing once at the end). Verify with a follow-up SELECT.
- **`db.mark_notified(conn, post_id)` takes a SINGLE id string, not a list** — calling it
  with `[id]` raises "type 'list' is not supported" and aborts the script before commit.
- **Screenshot recipe:** `CaptureScreenshot` wants `format: "SCREENSHOT_FORMAT_JPEG"`
  (or `_PNG`), returns base64 in `data`. Decode to a file and Read it.
- Dismiss Zillow's onboarding modals ("total monthly price", "commute times") and
  Apartments' AI-advisor tooltip before interacting.
- Both need a homepage **warm-up visit** first (sets the anti-bot cookie) before the
  search URL, especially Apartments (Akamai).

## StreetEasy — BY HAND (added 2026-12-01, user)
No usable API: StreetEasy (Zillow Group) has no public API, and its GraphQL backend
(`api-v6.streeteasy.com`) answers a plain request with a PerimeterX 403 even from a home IP. The
pages load fine in headful chromerpc, so it is gathered by hand like Zillow. Profile URLs:
`manual_sources.streeteasy` in `regions/jersey_city.yaml`.
- **RATE LIMIT — hard rule (user 2026-12-02, after runs hit the "Press & Hold" bot check).**
  `py scripts/fetch/streeteasy_budget.py start` first: SKIP = no StreetEasy this run (one session per
  8 h, so the 4-hourly task gathers it every other run; 24 h pause after a bot check). On GO, run
  `py scripts/fetch/streeteasy_budget.py load` before EVERY StreetEasy page load (warm-up included)
  and navigate only on OK: max 7 loads per session, 45 s apart (it waits for you). **Page 1 only**
  of each search — no `&page=N` paging. Gate from the search page; open a detail page only when a
  new in-scope unit's card isn't enough. On "Press & Hold" / access denied / captcha:
  `py scripts/fetch/streeteasy_budget.py blocked` and stop StreetEasy — never retry or solve it.
- **Warm up** on `https://streeteasy.com/`, then open the newest-first searches (one page per call):
  - `https://streeteasy.com/for-rent/jersey-city/price:-5000%7Cbeds%3E=2%7Cbaths%3E=2?sort_by=listed_desc`
  - `https://streeteasy.com/for-rent/hoboken/price:-5000%7Cbeds%3E=2%7Cbaths%3E=2?sort_by=listed_desc`
  - `https://streeteasy.com/for-rent/jersey-city/price:-2500%7Cbeds:1?sort_by=listed_desc` (and `/hoboken/`)
  - (paging `&page=N` exists but is NOT used — page 1 only, see the rate limit.) `beds=1` is ignored; the exact-beds filter is `beds:1`.
  - First visit shows a "Say hello to total monthly price" modal: click its "Got it" button by hand.
- **Search page = all you need to gate.** `script[type="application/ld+json"]` holds one
  `Apartment`/`SingleFamilyResidence`/`Accommodation` node per card (url, name, beds, full/partial
  baths, street/city/zip, `geo` lat/lng, floorSize, photo keys `/fp/<hash>-...`); the price is only
  on the card (`[data-testid="listing-card"]`: first `$N`, anchor href = listing URL). Join the two
  by URL (strip the query). Featured/Sponsored cards repeat on every page and can be out of filter
  (e.g. 2BR/1BA) — gate them like the rest.
- **Gate locally before opening anything:** scope (2+bd needs 2+ba and <= $5,000; 1BR <= $2,500;
  no studios), `geo.beyond_path_range`, `geo.classify()["unsafe"]`, skip what is already in the DB
  (same address + unit + price as a Zillow/Apartments row; StreetEasy photo keys are Zillow
  `photos.zillowstatic.com/fp/<hash>` keys, so a shared hash = the same listing), `db.is_blocked`.
- **StreetEasy's neighborhood labels and map pins can be WRONG for NJ.** 25 Hudson Ct (Society
  Hill, 2.6 mi from PATH) was labelled "Paulus Hook" with a pin by Exchange Place. Geocode the
  street address yourself (`fetch_detail.geocode`) and, if it disagrees with the pin by > 0.3 mi,
  look before trusting either. Run `scripts/fetch/locate.py <ids>` after inserting.
- **Detail page (one per call):** the Next.js flight payload (`self.__next_f.push`) carries the
  listing: `rentalId` (DB id = `se<rentalId>`), `daysOnMarket` + `onMarketAt` (recorded in the
  description facts; **StreetEasy has NO 30-day limit** — user 2026-12-01: add every matching unit
  however old, the user judges staleness; note "Newest" sort follows relists, so ages are mixed),
  `availableAt`, `bedroomCount`/`fullBathroomCount`/`halfBathroomCount`/`livingAreaSize`,
  `listedBy{name,phone}`, `sourceGroupLabel` (brokerage), `mlsNumber`, `monthsFree`,
  `netEffectiveRent`, `amenities.list`, `media.photos[].key`. The description is a reference
  (`"description":"$2f"`) to a text chunk `2f:T<hex byte length>,<text>` — slice by that length.
  HotPads-feed listings ("Hotpads Rentals") cut the body at ~1,000 chars with "..." (not a flag).
  Managed buildings (Liberty Harbor, Equity) may have 1 photo and no description (thin, not a flag).
- **Photos:** `https://photos.zillowstatic.com/fp/<key>-se_extra_large_1500_800.jpg` downloads
  fine by script (`fetch_detail.download_images`) and is the `image_urls` form.
- **Insert:** `db.insert_stub` + `db.update_detail(source='streeteasy', lat, lng, address,
  description + "[StreetEasy facts] ..." (agent/brokerage, days on market, months free, amenities),
  bedrooms, bathrooms, sqft, image_urls, contact_name, phone, source_extra JSON)`; `conn.commit()`.
- A listing at the same price for many months ("464 days on market") is often a stale or
  lead-gen ad — keep it anyway (no age limit on StreetEasy) and say so in the verdict.

## Managed buildings — once a day, BY HAND (added 2026-12-05, user)
A big managed building's Apartments.com card shows only its cheapest studio / 1-bed "from" price,
so the New-pill pass never sees its 2BR/2BA units (the 2026-12-05 audit found 8 such buildings in
PATH range). The list lives in the profile: `manual_sources.managed_buildings` (name, url, address).
- **Cadence:** once per 24 h (meta `last_buildings_check`), one building page per call, 20–40 s apart.
- **Read** the page text after scrolling "Pricing & Floor Plans": plan headers
  `$<price> <N> Beds <M> Baths <sqft> Sq Ft` and unit rows
  `Unit <no> price $<price> square feet <sqft> availability <date>`. Plans showing "Call for Rent" /
  "Not Available" have no available unit — ignore them (a 425 Summit 3BR "Call for Rent" plan sat next
  to a $3,055 studio row and fooled a naive regex).
- **Insert** each available in-scope unit not already in the DB (same street + unit, any source) as
  `source='apartments'`, id `ap<listingid>_<unit>`, url = the building page, title `<building> #<unit>`.
- **Remove** a building's `ap<listingid>_…` rows whose unit is no longer listed; **re-confirm** the
  ones still listed (`first_seen_at = now`, price updated) so `check_links`' 30-day age-out of
  manual-source rows doesn't drop a unit that is still available.
- **Grow the list:** a building card in the New set within 0.8 mi of a Midtown PATH that is not listed
  yet gets appended (the only profile edit the scheduled run may make).
- Buildings already read from their OWN site (`source='original'`, e.g. Newport, Avalon Cove, The Beacon)
  are not on this list.

## chromerpc
`refresh.py` launches a headful chromerpc on :50051 and (if no prebuilt binary) clones
+ builds it into an OS temp dir; it leaves it running for this manual gather. If you
need it standalone: a prebuilt binary may exist beside the repo, else
`python3 -c "import sys;sys.path.insert(0,'scripts');import refresh;refresh.ensure_chromerpc()"`.
When ALL stages (manual gather + vetting + outreach) are done, tear it down with
`python3 scripts/refresh.py --teardown-chromerpc`.

## Apartments.com photos (size codes + clean URLs)
Photo URLs look like `https://images1.apartments.com/i2/<hash>/<code>/<name>.jpg`; `<code>` is a
size preset, not a pixel width (`1024` returns HTTP 400). Measured 2026-11-27: `104` 180px,
`105` 165px, `118` 330px, `115` 325px, `117` 650px, `110` 882px, `102/103` 984px, `114` 1024px,
`113` 1080px, `111` 1240px, **`112` 1350x900 (use this for `image_urls`)**, `116` 2048px.
The CDN refuses scripted downloads (403), so vetting uses by-hand gallery screenshots, but the
browser loads the URLs fine, so the dashboard hotlinks them. When reading URLs out of the page
HTML, cut each at the first `&quot;` / quote / backslash and de-duplicate; URLs embedded in
JSON attributes otherwise keep a trailing `&quot;` and render as broken images.
