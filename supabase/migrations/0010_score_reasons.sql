-- One-line reasons shown in the detail view when a score is low (< 70):
--   trust_reason  why Trust (legit_score) is low
--   match_reason  why the displayed Match (area-adjusted fit_score) is low
alter table listings add column if not exists trust_reason text;
alter table listings add column if not exists match_reason text;
