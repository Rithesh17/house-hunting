-- Drop columns nothing reads (not the dashboard, not hydrate_from_supabase.py):
--   proximity_km  always null (old SF workplace-distance model)
--   dup_count     written by sync, never read
--   verification  Stage-2 notes; kept in the local DB, never restored from the cloud
--   updated_at    insert-time default, never read
alter table public.listings
  drop column if exists proximity_km,
  drop column if exists dup_count,
  drop column if exists verification,
  drop column if exists updated_at;
