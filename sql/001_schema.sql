
-- Enables the UUID genenartion 
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1) Asset Types (Gold Coins, Diamonds, Loyalty Points)
CREATE TABLE asset_types 
(
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  code TEXT NOT NULL UNIQUE,             
  name TEXT NOT NULL,                    
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2) Wallets (one per owner per asset type)
CREATE TABLE wallets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_type TEXT NOT NULL CHECK (owner_type IN ('USER','SYSTEM')),
  owner_id TEXT NOT NULL,                
  asset_type_id UUID NOT NULL REFERENCES asset_types(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (owner_type, owner_id, asset_type_id)
);

-- 3) Ledger Transactions (one logical transaction, many entries)
-- request_id is the idempotency key
CREATE TABLE ledger_transactions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  request_id TEXT NOT NULL UNIQUE,        
  txn_type TEXT NOT NULL CHECK (txn_type IN ('TOPUP','BONUS','SPEND')),
  description TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4) Ledger Entries (double-entry rows)
-- For every transaction: sum(credits) == sum(debits)
CREATE TABLE ledger_entries (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ledger_transaction_id UUID NOT NULL REFERENCES ledger_transactions(id) ON DELETE CASCADE,
  wallet_id UUID NOT NULL REFERENCES wallets(id),
  entry_type TEXT NOT NULL CHECK (entry_type IN ('DEBIT','CREDIT')),
  amount BIGINT NOT NULL CHECK (amount > 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE ledger_entries
ADD CONSTRAINT unique_tx_wallet
UNIQUE (ledger_transaction_id, wallet_id);

-- indexes
CREATE INDEX idx_wallets_owner ON wallets(owner_type, owner_id);
CREATE INDEX idx_entries_wallet ON ledger_entries(wallet_id);
CREATE INDEX idx_entries_txn ON ledger_entries(ledger_transaction_id);

--  a view to compute current balance from ledger 
CREATE VIEW wallet_balances AS
SELECT
  w.id AS wallet_id,
  w.owner_type,
  w.owner_id,
  at.code AS asset_code,
  COALESCE(SUM(
    CASE
      WHEN le.entry_type = 'CREDIT' THEN le.amount
      WHEN le.entry_type = 'DEBIT' THEN -le.amount
      ELSE 0
    END
  ), 0) AS balance
FROM wallets w
JOIN asset_types at ON at.id = w.asset_type_id
LEFT JOIN ledger_entries le ON le.wallet_id = w.id
GROUP BY w.id, w.owner_type, w.owner_id, at.code;