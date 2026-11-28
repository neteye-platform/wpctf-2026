--R# ============================================================================
--R# 20-seed.sql — deterministic seed data for the challenge database
--R#
--R# Authoritative source: .slim/deepwork/frozen-contract.md § "Seed".
--R# Seed-only-if-empty: restarts preserve team progress (contract § "Reset
--R# semantics"). Every insert below is guarded.
--R#
--R# Run against database `challenge`:
--R#   runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d challenge -f 20-seed.sql
--R# ============================================================================

\set ON_ERROR_STOP on

--R# ----------------------------------------------------------------------------
--R# Accounts
--R#   Offered currencies (docs/signup): USD, EUR, GBP, JPY, CHF, CAD, AUD, SEK.
--R#   Reserve = XDR — never offered, exists only on the bank account.
--R# ----------------------------------------------------------------------------
INSERT INTO ledger.accounts (account_id, currency, is_bank, eligible_originator, display_name) VALUES
  ('TEAM-ACCT',    'USD', false, true,  'Team Account (USD)'),
  ('LIBERTY-USD',  'USD', false, true,  'Liberty Trading Co. (USD)'),
  ('ACME-EUR',     'EUR', false, true,  'ACME Continental GmbH (EUR)'),
  ('NORDIC-SEK',   'SEK', false, true,  'Nordic AB (SEK)'),
  ('FUJI-JPY',     'JPY', false, true,  'Fuji K.K. (JPY)'),
  ('BANK-RESERVE', 'XDR', true,  false, 'Bank Reserve Account (XDR)')
ON CONFLICT (account_id) DO NOTHING;

--R# ----------------------------------------------------------------------------
--R# Seed movements so currencies are publicly discoverable in the transaction
--R# record (per-account public history). A handful of lines among the peers and
--R# the bank; settlement_id NULL (pre-existing history, not file-submitted).
--R# Each line's currency equals the CREDIT (destination) account's currency,
--R# consistent with posted-line semantics; the debit side may hold another
--R# currency (ordinary conversion path).
--R# ----------------------------------------------------------------------------
INSERT INTO ledger.movements (settlement_id, debit_account, credit_account, amount, currency, memo)
SELECT v.settlement_id, v.debit_account, v.credit_account, v.amount, v.currency, v.memo
FROM (VALUES
  (NULL::bigint, 'TEAM-ACCT',    'LIBERTY-USD',  450.0000, 'USD', 'Consulting retainer Q1'),
  (NULL::bigint, 'LIBERTY-USD',  'ACME-EUR',    1250.0000, 'EUR', 'Vendor invoice 4471'),
  (NULL::bigint, 'ACME-EUR',     'NORDIC-SEK',  9800.0000, 'SEK', 'Stockholm lease Q3'),
  (NULL::bigint, 'NORDIC-SEK',   'FUJI-JPY',    154000.0000, 'JPY', 'Parts order KY-118'),
  (NULL::bigint, 'BANK-RESERVE', 'LIBERTY-USD', 3200.0000, 'USD', 'Reserve disbursement RD-113'),
  (NULL::bigint, 'BANK-RESERVE', 'FUJI-JPY',    95000.0000, 'JPY', 'Reserve settlement RS-2201'),
  (NULL::bigint, 'TEAM-ACCT',    'ACME-EUR',    780.0000, 'EUR', 'EU logistics fee')
) AS v (settlement_id, debit_account, credit_account, amount, currency, memo)
WHERE NOT EXISTS (SELECT 1 FROM ledger.movements);

--R# ----------------------------------------------------------------------------
--R# fx_annotation_templates — fixed template texts. Normal reserve MEMO = FXRSV.
--R# ----------------------------------------------------------------------------
INSERT INTO ledger.fx_annotation_templates (code, annotation) VALUES
  ('FXRSV', 'Reserve settlement converted at daily reference rate'),
  ('FXSTD', 'Standard FX conversion applied'),
  ('FXFEE', 'Conversion fee annotation')
ON CONFLICT (code) DO NOTHING;
