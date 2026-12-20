-- 0022: the public API may read a coverage row's period (20 Dec 2026; notes A32, D32).
--
-- The coverage register now keeps a period per row (a term such as "2025-30", a year, or
-- "current") in the existing coverage_key column, which is already part of the row's unique
-- key, so no column is added. The public place pages prefer the current period's row and
-- show the period, so pap_read needs this one more column. rti_request_id, adapter_key and
-- import_batch_id stay hidden.

GRANT SELECT (coverage_key) ON coverage_entry TO pap_read;
