-- Removes the loading-list triggers, scans, added rolls, loading lists and their sequence.
DROP TRIGGER IF EXISTS dispatch_loads_status_sync ON dispatch_loads;
DROP TRIGGER IF EXISTS load_scans_require_open_load ON dispatch_load_scans;
DROP FUNCTION IF EXISTS dispatch_loads_status_sync();
DROP FUNCTION IF EXISTS load_scans_require_open_load();
DROP TABLE IF EXISTS dispatch_load_scans;
DROP TABLE IF EXISTS dispatch_load_rolls;
DROP TABLE IF EXISTS dispatch_loads;
DROP SEQUENCE IF EXISTS load_no_seq;
