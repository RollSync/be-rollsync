-- The least-privilege database user the API and worker log in as (rollsync_app).
-- It reads and writes data but can't change the schema, can't touch the
-- migration table, and can't rewrite history tables.
--
-- deploy.sh runs this after every migration, as the schema owner, so tables a
-- later migration adds get their grants too. Safe to run any number of times.
-- The password comes from APP_DB_PASSWORD in the environment, never this file;
-- to rotate it, change .env and deploy again.

\set ON_ERROR_STOP on
\getenv app_password APP_DB_PASSWORD

BEGIN;

SELECT 'CREATE ROLE rollsync_app LOGIN'
WHERE  NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'rollsync_app')
\gexec

ALTER ROLE rollsync_app WITH LOGIN PASSWORD :'app_password';

SELECT format('GRANT CONNECT ON DATABASE %I TO rollsync_app', current_database())
\gexec

GRANT USAGE ON SCHEMA public TO rollsync_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO rollsync_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rollsync_app;

-- Tables and sequences the owner creates later start with the same rights.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO rollsync_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO rollsync_app;

-- Only the migration runner (the owner) reads or writes migration state.
REVOKE ALL ON schema_migrations FROM rollsync_app;

-- History: insert-only.
REVOKE UPDATE, DELETE ON audit_log, roll_movements, stock_count_lines, stock_count_targets,
                         stock_snapshots
    FROM rollsync_app;

-- Business records: closed, cancelled, superseded or retired, never deleted.
-- ON DELETE CASCADE / SET NULL from rolls still works: Postgres runs it as the
-- table owner. The app may still delete rolls (cancel inward), offer_items of a
-- draft offer, user_mfa and recovery codes (2FA reset), sessions,
-- notification_prefs, and sent outbox rows older than 90 days.
REVOKE DELETE ON dispatch_loads, dispatch_load_scans, dispatch_swaps, stock_counts,
                 stock_count_results, packing_lists, packing_list_lines, inward_recon_lines,
                 spec_prices, offers, alerts, notification_kinds
    FROM rollsync_app;

COMMIT;
