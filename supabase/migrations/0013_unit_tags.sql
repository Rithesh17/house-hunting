-- Unit tags: what a unit LACKS that a renter would normally expect ("Shared laundry",
-- "Kitchenette", "Railroad layout", ...; vocabulary = db.UNIT_TAGS). Shown as small chips
-- in the detail view; a normal unit has none.
alter table listings add column if not exists unit_tags jsonb;
