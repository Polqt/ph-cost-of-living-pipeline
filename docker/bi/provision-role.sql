\set ON_ERROR_STOP on
\getenv bi_user BI_DB_USER
\getenv bi_password BI_DB_PASSWORD
\getenv database_owner POSTGRES_USER

SELECT format('CREATE ROLE %I', :'bi_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'bi_user')
\gexec

SELECT format(
    'ALTER ROLE %I WITH LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
    :'bi_user',
    :'bi_password'
)
\gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), :'bi_user')
\gexec

SELECT format('REVOKE ALL ON SCHEMA %I FROM %I', nspname, :'bi_user')
FROM pg_namespace
WHERE nspname IN ('raw', :'staging_schema')
\gexec

SELECT format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM %I', nspname, :'bi_user')
FROM pg_namespace
WHERE nspname IN ('raw', :'staging_schema')
\gexec

SELECT format(
    'DO $bi$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = %L) THEN RAISE EXCEPTION ''Configured marts schema does not exist''; END IF; END $bi$',
    :'marts_schema'
)
\gexec

SELECT format('REVOKE ALL ON SCHEMA %I FROM %I', :'marts_schema', :'bi_user')
\gexec

SELECT format('GRANT USAGE ON SCHEMA %I TO %I', :'marts_schema', :'bi_user')
\gexec

SELECT format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM %I', :'marts_schema', :'bi_user')
\gexec

SELECT format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I', :'marts_schema', :'bi_user')
\gexec

SELECT format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I REVOKE ALL ON TABLES FROM %I',
    :'database_owner',
    :'marts_schema',
    :'bi_user'
)
\gexec

SELECT format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT ON TABLES TO %I',
    :'database_owner',
    :'marts_schema',
    :'bi_user'
)
\gexec
