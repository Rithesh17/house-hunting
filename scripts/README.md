# scripts/

Every script runs from the **repo root**: `py scripts/<group>/<name>.py` (`python3` on
macOS/Linux). No absolute paths: the project root is found from each file's own location.
Each folder has a `_paths.py` that puts the sibling folders on `sys.path`, so modules
import each other flat (`import db`, `import common`).

## Setup (any machine)
1. Python 3.11+ and `pip install -r requirements.txt`.
2. `cp .env.example .env` and fill in Supabase (+ Telegram / Gmail only if you use them).
3. For the by-hand browser work (Zillow, Apartments.com, Zumper detail, Craigslist
   contacts): Google Chrome, `grpcurl`, and Go on PATH. `refresh.py` clones and builds
   [chromerpc](https://github.com/accretional/chromerpc) when no binary is found.
4. `py scripts/lib/db.py init`, then `py scripts/publish/hydrate_from_supabase.py` to
   restore the local database from the cloud copy.

## Layout
| Folder | What's in it |
|---|---|
| `refresh.py` | One command for the scripted part of a refresh (see below). |
| `lib/` | Shared modules: `common` (config, region profile, HTTP), `db` (SQLite schema + CLI), `geo` (area tiers, PATH distances, official crime model), `filters` (hard gates). |
| `fetch/` | Craigslist (`fetch_listings`, `fetch_detail`), Zumper pins (`fetch_zumper`), dead-link pruning (`check_links`), reverse geocoding (`locate`), by-hand chromerpc primitives (`fetch_cl_contacts`). |
| `vet/` | Research bundles (`research` + `verify_dre`, `owner_lookup`, `market_comps`), vetting batches (`batches`), applying verdicts (`apply_verdicts`), cross-source dedup (`dedup`). |
| `publish/` | Cloud read-model (`sync_supabase`, `hydrate_from_supabase`), cleanup (`purge_db`, `purge_images`), Telegram digest (`notify`). |
| `outreach/` | Email (`send_email`, `read_replies`). Never run automatically. |
| `area/` | Official crime model (`build_crime_model`), the `/neighborhood/` article (`build_neighborhood_page`) and the OSM amenities file for the Nearby section (`build_pois`). |
| `ops/` | `win_refresh.ps1` (the unattended refresh: fetch + headless Claude) and `install_task.ps1` (registers it in Task Scheduler: at log-on + every 4 h; `-Remove` to uninstall). |

## A refresh, in order
1. `py scripts/refresh.py`: hydrate from Supabase, pull Craigslist + Zumper pins,
   detail + photos + gates, reverse geocode, prune dead links, dedup, research
   bundles, publish.
2. By hand (see `MANUAL_SOURCES.md`): Zillow, Apartments.com, Zumper detail.
3. Vet: `py scripts/vet/batches.py`, subagents write `data/_verdicts_*.json`, then
   `py scripts/vet/apply_verdicts.py` and `py scripts/vet/dedup.py`.
4. Publish: `py scripts/publish/sync_supabase.py`, then
   `py scripts/publish/purge_images.py --all`.

Crime model (a few times a year): `py scripts/area/build_crime_model.py` then
`py scripts/area/build_neighborhood_page.py`, then sync.
Amenities (every week or two): `py scripts/area/build_pois.py`, then sync.
