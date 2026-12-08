-- Rollback 0014: drop the portrait file name from the public person projection.
ALTER TABLE person_current DROP COLUMN photo_file;
