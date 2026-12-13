#!/bin/bash
# Read-only role for Grafana, so dashboards can never modify hub data.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE ROLE grafana_ro LOGIN PASSWORD '${GRAFANA_DB_PASSWORD}';
GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO grafana_ro;
GRANT USAGE ON SCHEMA public TO grafana_ro;
DO \$grant\$
DECLARE
    table_name text;
BEGIN
    FOR table_name IN
        SELECT tablename
        FROM pg_tables
        WHERE schemaname = 'public'
          AND tablename NOT IN ('roles', 'users', 'user_sessions', 'app_settings')
    LOOP
        EXECUTE format('GRANT SELECT ON TABLE public.%I TO grafana_ro', table_name);
    END LOOP;
END;
\$grant\$;
-- Default privileges cannot exclude tables by name. Migration 0005 revokes this
-- grant from the authentication/settings tables after Alembic creates them.
ALTER DEFAULT PRIVILEGES FOR ROLE "${POSTGRES_USER}" IN SCHEMA public GRANT SELECT ON TABLES TO grafana_ro;
SQL
