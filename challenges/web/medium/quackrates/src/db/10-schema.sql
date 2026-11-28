--R# ============================================================================
--R# 10-schema.sql — challenge database schema (idempotent)
--R#
--R# Authoritative source: .slim/deepwork/frozen-contract.md § "Schema".
--R# Column names/types are FROZEN; do not rename, reorder informally, or add
--R# columns without updating the contract first.
--R#
--R# Run against database `challenge` as a superuser:
--R#   runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d challenge -f 10-schema.sql
--R#
--R# Notes pinned by the contract:
--R#   * NO foreign key on shared.rate_annotations.movement_id
--R#     (the SQLi UNION injects a literal 1; an FK would break the payload).
--R#   * CHECK (char_length(annotation) <= 512) on shared.rate_annotations MUST
--R#     be preserved.
--R# ============================================================================

\set ON_ERROR_STOP on

CREATE SCHEMA IF NOT EXISTS ledger;
CREATE SCHEMA IF NOT EXISTS shared;

--R# Customer and operator accounts. Currency is immutable per ADR-0001.
CREATE TABLE IF NOT EXISTS ledger.accounts (
  account_id          text PRIMARY KEY,
  currency            text NOT NULL,
  is_bank             boolean NOT NULL DEFAULT false,
  eligible_originator boolean NOT NULL DEFAULT true,
  display_name        text
);

--R# Submitted settlement files. status: ACCEPTED | REJECTED
CREATE TABLE IF NOT EXISTS ledger.settlements (
  settlement_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  originator    text NOT NULL,
  currency      text NOT NULL,
  file_date     text,
  submitted_at  timestamptz NOT NULL DEFAULT now(),
  status        text NOT NULL
);

--R# GET /:id projection = NOT ground truth (verdict array rendered per line).
CREATE TABLE IF NOT EXISTS ledger.settlement_line_verdicts (
  settlement_id bigint NOT NULL REFERENCES ledger.settlements(settlement_id),
  line_no       int    NOT NULL,
  verdict       text   NOT NULL,
  detail        text,
  PRIMARY KEY (settlement_id, line_no)
);

--R# PUBLIC ground truth: the posted movements.
CREATE TABLE IF NOT EXISTS ledger.movements (
  movement_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  settlement_id bigint,
  debit_account  text        NOT NULL,
  credit_account text        NOT NULL,
  amount         numeric(20,4) NOT NULL,
  currency       text        NOT NULL,
  memo           text,
  created_at     timestamptz NOT NULL DEFAULT now()
);

--R# Fixed, non-player-owned annotation texts (reserve path reads via raw SQLi sink).
CREATE TABLE IF NOT EXISTS ledger.fx_annotation_templates (
  code       text PRIMARY KEY,
  annotation text NOT NULL
);

--R# Ordinary (safe, parameterized) annotator target. NEVER shared.rate_annotations.
CREATE TABLE IF NOT EXISTS ledger.fx_ordinary_annotations (
  annotation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  movement_id   bigint NOT NULL,
  annotation    text   NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);

--R# XSS sink feed. NO FK on movement_id (contract). 512-char CHECK is load-bearing.
CREATE TABLE IF NOT EXISTS shared.rate_annotations (
  annotation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  movement_id   bigint NOT NULL,
  annotation    text NOT NULL CHECK (char_length(annotation) <= 512),
  created_at    timestamptz NOT NULL DEFAULT now()
);

--R# ----------------------------------------------------------------------------
--R# Re-assert ledger_app grants (owner is postgres; identity sequences need
--R# explicit USAGE/SELECT for ledger_app INSERTs). Mirrors 00-init.sql.
--R# ----------------------------------------------------------------------------
GRANT USAGE ON SCHEMA ledger TO ledger_app;
GRANT USAGE ON SCHEMA shared TO ledger_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES    IN SCHEMA ledger TO ledger_app;
GRANT SELECT, INSERT                 ON ALL TABLES    IN SCHEMA shared TO ledger_app;
GRANT USAGE, SELECT                  ON ALL SEQUENCES IN SCHEMA ledger TO ledger_app;
GRANT USAGE, SELECT                  ON ALL SEQUENCES IN SCHEMA shared TO ledger_app;
