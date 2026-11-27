-- Google Maps walking directions from the nearest Midtown PATH station to the listing,
-- precomputed at sync time (a plain Maps URL: no API key, no request on our side).
alter table listings add column if not exists walk_url text;
