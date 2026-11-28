--R# ============================================================================
--R# 00-init.sql — roles, databases, schemas, and grants (idempotent)
--R#
--R# Authoritative source: .slim/deepwork/frozen-contract.md § "PostgreSQL"
--R#
--R# Run as a superuser against the maintenance database:
--R#   runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d postgres -f 00-init.sql
--R#
--R# Role passwords are taken from environment variables (psql \getenv, PG >= 15):
--R#   LEDGER_DB_PASSWORD  -> role ledger_app
--R#   KC_DB_PASSWORD      -> role keycloak
--R# The entrypoint always exports both before invoking this file.
--R# ============================================================================

\set ON_ERROR_STOP on
\getenv ledger_pw LEDGER_DB_PASSWORD
\getenv kc_pw KC_DB_PASSWORD

--R# ----------------------------------------------------------------------------
--R# 1. Roles (idempotent create; password is (re)applied on every run so a
--R#    restart with a rotated secret stays consistent)
--R# ----------------------------------------------------------------------------
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledger_app') THEN
--R# No SUPERUSER, no CREATEDB, no role attributes beyond LOGIN.
    CREATE ROLE ledger_app LOGIN;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'keycloak') THEN
    CREATE ROLE keycloak LOGIN;
  END IF;
END
$$;

ALTER ROLE ledger_app LOGIN PASSWORD :'ledger_pw';
ALTER ROLE keycloak  LOGIN PASSWORD :'kc_pw';

--R# ----------------------------------------------------------------------------
--R# 2. Databases (guarded CREATE via \gexec; CREATE has no IF NOT EXISTS)
--R# ----------------------------------------------------------------------------
SELECT 'CREATE DATABASE challenge OWNER postgres'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'challenge')\gexec

SELECT 'CREATE DATABASE keycloak OWNER keycloak'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'keycloak')\gexec

--R# (Cross-database isolation is applied AFTER each database is created below —
--R#  a REVOKE against a not-yet-existing database would silently no-op.)

--R# ----------------------------------------------------------------------------
--R# 3. challenge database: cross-DB isolation + least-privilege grants
--R# ----------------------------------------------------------------------------
\connect challenge

--R# Isolation for `challenge` (now that it exists): no PUBLIC connect, explicit
--R# grants only. keycloak role has no business connecting here; ledger_app does.
REVOKE CONNECT ON DATABASE challenge FROM PUBLIC;
REVOKE CONNECT ON DATABASE challenge FROM keycloak;
GRANT  CONNECT ON DATABASE challenge TO ledger_app;

CREATE SCHEMA IF NOT EXISTS ledger;
CREATE SCHEMA IF NOT EXISTS shared;

--R# USAGE only on schema visibility; no CREATE (no DDL) anywhere.
GRANT USAGE ON SCHEMA ledger TO ledger_app;
GRANT USAGE ON SCHEMA shared TO ledger_app;

--R# Default privileges so tables/sequences created later (by 10-schema.sql,
--R# which runs as postgres) are reachable by ledger_app without re-running
--R# this file. ledger.* gets full DML; shared gets SELECT+INSERT only.
ALTER DEFAULT PRIVILEGES IN SCHEMA ledger
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ledger_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA ledger
  GRANT USAGE, SELECT ON SEQUENCES TO ledger_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA shared
  GRANT SELECT, INSERT ON TABLES TO ledger_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA shared
  GRANT USAGE, SELECT ON SEQUENCES TO ledger_app;

--R# Belt & suspenders for the restart path where objects already exist.
--R# (Covers identity sequences: ledger_app INSERTs into identity-column tables.)
--R# Contract mapping:
--R#   SELECT/INSERT/UPDATE/DELETE on ledger.*   (incl. SELECT on fx_annotation_templates)
--R#   SELECT + INSERT on shared.rate_annotations
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES    IN SCHEMA ledger TO ledger_app;
GRANT SELECT, INSERT                 ON ALL TABLES    IN SCHEMA shared TO ledger_app;
GRANT USAGE, SELECT                  ON ALL SEQUENCES IN SCHEMA ledger TO ledger_app;
GRANT USAGE, SELECT                  ON ALL SEQUENCES IN SCHEMA shared TO ledger_app;

--R# ----------------------------------------------------------------------------
--R# 4. keycloak database: keycloak role must own public schema (PG 15+ no longer
--R#    grants non-owner CREATE there; Keycloak's Liquibase needs to create).
--R# ----------------------------------------------------------------------------
\connect keycloak

--R# Isolation for `keycloak` (now that it exists): PUBLIC and ledger_app get no
--R# connect; the keycloak role keeps it (frozen contract: ledger_app has NO
--R# access to the keycloak DB).
REVOKE ALL ON DATABASE keycloak FROM PUBLIC;
REVOKE CONNECT ON DATABASE keycloak FROM ledger_app;
GRANT  CONNECT ON DATABASE keycloak TO keycloak;

ALTER SCHEMA public OWNER TO keycloak;
