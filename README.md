# SF House-Hunting Assistant

A PC-local tool that finds affordable San Francisco rentals (1BR/1BA or spacious
studios, ≤ $2,000) in safe, park-adjacent neighborhoods — **driven by Claude
Code**. Claude scrapes Craigslist, *looks at the photos and reads each post with
its own vision* to weed out scams, scores how well each fits you, pushes the
winners to **Telegram**, and plots everything on a **local map dashboard**.

> You run Claude Code and say *"fetch the latest listings."* It does the rest.
> See [`CLAUDE.md`](CLAUDE.md) for the playbook Claude follows.

## One-time setup
1. **Install Python deps**
   ```
   py -m pip install -r requirements.txt
   ```
2. **Create the database**
   ```
   py scripts/lib/db.py init
   ```
3. **Set up Telegram alerts** (optional but recommended)
   - In Telegram, message **@BotFather** → `/newbot` → copy the **token**.
   - Message your new bot once, then open
     `https://api.telegram.org/bot<TOKEN>/getUpdates` to find your **chat id**
     (or message **@userinfobot**).
   - Copy `.env.example` to `.env` and fill in `TELEGRAM_BOT_TOKEN` and
     `TELEGRAM_CHAT_ID`.

## Daily use
1. Open Claude Code in this folder and say **"fetch the latest listings."**
   Claude runs discovery → detail+photos → vets each one → Telegram → summary.
2. Browse everything on the public dashboard (`VERCEL_DASHBOARD_URL`): the listing
   grid, `/map/` and `/neighborhood/`. To preview changes locally:
   ```
   py -m http.server 8765 --directory dashboard     # http://localhost:8765
   ```

## Public dashboard
`dashboard/` is a static site on Vercel (deployed on every push to `main`) that reads
the Supabase read-model with the public anon key. `py scripts/publish/sync_supabase.py`
publishes the local database to it.

## Configuration
Edit [`config.yaml`](config.yaml): price cap, the list of areas (with Craigslist
`nh` neighborhood codes) and their weights, room-type passes, the spacious-studio
sqft floor, and the Telegram notify thresholds.

## Manual / debugging commands
```
py scripts/fetch/fetch_listings.py --area "Inner Richmond" --room 1br
py scripts/fetch/fetch_detail.py 7934851693
py scripts/vet/research.py 7934851693          # Stage-2 research bundle
py scripts/vet/verify_dre.py 01717299          # check a CA DRE license
py scripts/publish/notify.py 7934851693 --force
py scripts/lib/db.py list --status vetted
py scripts/lib/db.py show 7934851693
```

## How it works
`fetch_listings` runs one filtered pass per (area × room type) so each Craigslist
query is tight, then paginates the whole result set. `fetch_detail` parses the
post and downloads photos locally. **Claude** views the photos + description and
writes a verdict (legit + fit). `notify` sends non-scam winners to Telegram.
`serve` is a Flask app backed by SQLite that renders the Leaflet/OpenStreetMap
dashboard. Everything runs on your PC — no cloud.
