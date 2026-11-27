-- Marketing / building name of a listing when it has one beyond the street address
-- (e.g. "Newport Rentals", "Hamilton House"). Authored at vetting time; shown on the
-- dashboard as a small label on the listing photo. Null when the unit is just an address.
alter table listings add column if not exists building_name text;
