-- Address split for display, precomputed at sync time:
--   street    "112 Waverly St"            (house number + street; no unit)
--   locality  "Jersey City, NJ 07306"     (city, state, ZIP)
alter table listings add column if not exists street text;
alter table listings add column if not exists locality text;
