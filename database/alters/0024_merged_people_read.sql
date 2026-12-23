-- 0024: the public API may read which person IDs were merged (23 Dec 2026).
--
-- Since the person merges of 17 Dec 2026, public reads fold a retired person ID into the person
-- who was kept (pap/api/common/merged.py), through person_redirect. No alter granted pap_read
-- that table, so on a database built from the alters /promises, /manifestos and /people/{id}
-- answered 500. The table holds only IDs and audit columns; merge_log, which holds the reason
-- and who decided, stays hidden.

GRANT SELECT ON person_redirect TO pap_read;
