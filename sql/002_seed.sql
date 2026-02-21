-- 1) Asset Types
INSERT INTO asset_types (code, name) VALUES
  ('GOLD', 'Gold Coins'),
  ('DIAMOND', 'Diamonds'),
  ('LOYALTY', 'Loyalty Points')
ON CONFLICT (code) DO NOTHING;

-- Helper: get asset_type ids
WITH assets AS 
(
  SELECT id, code FROM asset_types WHERE code IN ('GOLD','DIAMOND','LOYALTY')
)

-- 2) System Wallets (TREASURY and REVENUE) for GOLD (minimum)
INSERT INTO wallets (owner_type, owner_id, asset_type_id)
SELECT 'SYSTEM', 'TREASURY', a.id
FROM assets a
WHERE a.code = 'GOLD'
ON CONFLICT DO NOTHING;

WITH assets AS 
(
  SELECT id, code FROM asset_types WHERE code IN ('GOLD','DIAMOND','LOYALTY')
)
INSERT INTO wallets (owner_type, owner_id, asset_type_id)
SELECT 'SYSTEM', 'REVENUE', a.id
FROM assets a
WHERE a.code = 'GOLD'
ON CONFLICT DO NOTHING;

-- 3) User wallets (2 sample users) for GOLD (minimum)
WITH gold AS (
  SELECT id FROM asset_types WHERE code = 'GOLD'
)
INSERT INTO wallets (owner_type, owner_id, asset_type_id)
SELECT 'USER', 'user_1', gold.id FROM gold
ON CONFLICT DO NOTHING;

WITH gold AS (
  SELECT id FROM asset_types WHERE code = 'GOLD'
)
INSERT INTO wallets (owner_type, owner_id, asset_type_id)
SELECT 'USER', 'user_2', gold.id FROM gold
ON CONFLICT DO NOTHING;

-- 4) Give initial balance to user_1 and user_2 using ledger entries
-- user_1 gets 1000 GOLD, user_2 gets 500 GOLD (from TREASURY)

-- Seed txn for user_1
WITH
gold AS (SELECT id AS asset_id FROM asset_types WHERE code='GOLD'),
treasury AS (
  SELECT w.id AS wallet_id FROM wallets w
  JOIN gold g ON w.asset_type_id = g.asset_id
  WHERE w.owner_type='SYSTEM' AND w.owner_id='TREASURY'
),
u1 AS (
  SELECT w.id AS wallet_id FROM wallets w
  JOIN gold g ON w.asset_type_id = g.asset_id
  WHERE w.owner_type='USER' AND w.owner_id='user_1'
),
tx AS (
  INSERT INTO ledger_transactions (request_id, txn_type, description, metadata)
  VALUES ('seed_user1_1000_gold', 'BONUS', 'Seed balance for user_1', '{}'::jsonb)
  ON CONFLICT (request_id) DO NOTHING
  RETURNING id
)
INSERT INTO ledger_entries (ledger_transaction_id, wallet_id, entry_type, amount)
SELECT tx.id, u1.wallet_id, 'CREDIT', 1000 FROM tx, u1
UNION ALL
SELECT tx.id, treasury.wallet_id, 'DEBIT', 1000 FROM tx, treasury;

-- Seed txn for user_2
WITH
gold AS (SELECT id AS asset_id FROM asset_types WHERE code='GOLD'),
treasury AS (
  SELECT w.id AS wallet_id FROM wallets w
  JOIN gold g ON w.asset_type_id = g.asset_id
  WHERE w.owner_type='SYSTEM' AND w.owner_id='TREASURY'
),
u2 AS (
  SELECT w.id AS wallet_id FROM wallets w
  JOIN gold g ON w.asset_type_id = g.asset_id
  WHERE w.owner_type='USER' AND w.owner_id='user_2'
),
tx AS (
  INSERT INTO ledger_transactions (request_id, txn_type, description, metadata)
  VALUES ('seed_user2_500_gold', 'BONUS', 'Seed balance for user_2', '{}'::jsonb)
  ON CONFLICT (request_id) DO NOTHING
  RETURNING id
)
INSERT INTO ledger_entries (ledger_transaction_id, wallet_id, entry_type, amount)
SELECT tx.id, u2.wallet_id, 'CREDIT', 500 FROM tx, u2
UNION ALL
SELECT tx.id, treasury.wallet_id, 'DEBIT', 500 FROM tx, treasury;