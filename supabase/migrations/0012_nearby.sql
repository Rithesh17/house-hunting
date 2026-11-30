-- "Nearby" section of the detail view: [[label, sentence], ...] for grocery / gym /
-- coffee / restaurants / laundromat within ~10 min walk, built at sync time from
-- OpenStreetMap (scripts/lib/nearby.py).
alter table listings add column if not exists nearby jsonb;
