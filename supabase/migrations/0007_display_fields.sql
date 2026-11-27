-- Display fields precomputed at sync time so the dashboard only loads and shows data:
--   short_address  "112 Waverly St, Jersey City" (street + number, city; no unit/state/zip)
--   region         neighbourhood's first part, e.g. "The Heights"
--   path_station   nearest PATH station with service to Midtown Manhattan (33rd St)
--   path_miles     straight-line miles to that station
alter table listings add column if not exists short_address text;
alter table listings add column if not exists region text;
alter table listings add column if not exists path_station text;
alter table listings add column if not exists path_miles double precision;
