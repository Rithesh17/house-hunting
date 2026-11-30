-- Safety box hover text in the detail view: what the listing's Safe / Caution / Avoid
-- rating is based on (gunfire and violent incidents nearby, or the town rule), built at
-- sync time by geo.area_note().
alter table listings add column if not exists area_note text;
