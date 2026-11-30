-- Safety box hover table: gunfire and assault/robbery counts around a Jersey City block,
-- {"quarter": [gunfire, violent], "half": [gunfire, violent]} (geo.area_counts at sync).
alter table listings add column if not exists area_counts jsonb;
