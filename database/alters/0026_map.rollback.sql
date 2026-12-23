-- Rollback 0026: no public map, settings or waiting uploads.
-- Published shapes stay in `boundary`, with their claims. Uploads still waiting are dropped.
REVOKE SELECT ON boundary, pin_code_ward FROM pap_read;
DROP TABLE map_upload_event;
DROP TABLE map_upload_item;
DROP TABLE map_upload;
DROP TABLE map_setting;
