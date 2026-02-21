from psycopg.rows import dict_row
from app.db import get_connection
from fastapi import HTTPException
from typing import Optional
import uuid

def get_balance(cur, user_id, asset_code):
    cur.execute(
        """
        SELECT balance
        FROM wallets
        WHERE user_id = %s AND asset_code = %s
        """,
        (user_id, asset_code)
    )
    row = cur.fetchone()
    return row["balance"] if row else 0


def topup_wallet(*, request_id: str, user_id: str, asset_code: str, amount: int, description: str):
    with get_connection() as conn:
        conn.autocommit = False
        try:
            with conn.cursor(row_factory=dict_row) as cur:

                # Idempotency check
                cur.execute("""
                    SELECT id
                    FROM ledger_transactions
                    WHERE request_id = %s
                """, (request_id,))
                existing_txn = cur.fetchone()

                if existing_txn:
                    ledger_id = str(existing_txn["id"])

                    # Fetch balances
                    cur.execute("""
                        SELECT balance
                        FROM wallet_balances
                        WHERE owner_type = 'USER'
                        AND owner_id = %s
                        AND asset_code = %s
                    """, (user_id, asset_code))
                    user_balance = cur.fetchone()["balance"]

                    cur.execute("""
                        SELECT balance
                        FROM wallet_balances
                        WHERE owner_type = 'SYSTEM'
                        AND owner_id = 'TREASURY'
                        AND asset_code = %s
                    """, (asset_code,))
                    treasury_balance = cur.fetchone()["balance"]

                    return {
                        "ledger_transaction_id": ledger_id,
                        "request_id": request_id,
                        "status": "already_processed",
                        "user_id": user_id,
                        "asset_code": asset_code,
                        "amount": amount,
                        "user_balance": int(user_balance),
                        "treasury_balance": int(treasury_balance)
                    }
                # Get asset type
                cur.execute("""
                    SELECT id
                    FROM asset_types
                    WHERE code = %s
                """, (asset_code,))
                asset = cur.fetchone()

                if not asset:
                    raise HTTPException(404, "Asset type not found")

                asset_id = asset["id"]

                #  Ensure USER wallet exists
                cur.execute("""
                    INSERT INTO wallets (owner_type, owner_id, asset_type_id)
                    VALUES ('USER', %s, %s)
                    ON CONFLICT DO NOTHING
                """, (user_id, asset_id))

                cur.execute("""
                    SELECT id
                    FROM wallets
                    WHERE owner_type = 'USER'
                      AND owner_id = %s
                      AND asset_type_id = %s
                """, (user_id, asset_id))
                user_wallet = cur.fetchone()

                user_wallet_id = user_wallet["id"]

                #  Ensure TREASURY wallet exists
                cur.execute("""
                    INSERT INTO wallets (owner_type, owner_id, asset_type_id)
                    VALUES ('SYSTEM', 'TREASURY', %s)
                    ON CONFLICT DO NOTHING
                """, (asset_id,))

                cur.execute("""
                    SELECT id
                    FROM wallets
                    WHERE owner_type = 'SYSTEM'
                      AND owner_id = 'TREASURY'
                      AND asset_type_id = %s
                """, (asset_id,))
                treasury_wallet = cur.fetchone()

                treasury_wallet_id = treasury_wallet["id"]

                #  Lock both wallets in stable order (deadlock safe)
                first, second = sorted([str(user_wallet_id), str(treasury_wallet_id)])

                cur.execute("SELECT id FROM wallets WHERE id = %s FOR UPDATE", (first,))
                cur.execute("SELECT id FROM wallets WHERE id = %s FOR UPDATE", (second,))

                #  Create ledger transaction
                ledger_id = str(uuid.uuid4())

                cur.execute("""
                    INSERT INTO ledger_transactions
                    (id, request_id, txn_type, description, metadata)
                    VALUES (%s, %s, 'TOPUP', %s, '{}'::jsonb)
                """, (
                    ledger_id,
                    request_id,
                    description
                ))

                # Double-entry rows

                # USER gets CREDIT
                cur.execute("""
                    INSERT INTO ledger_entries
                    (ledger_transaction_id, wallet_id, entry_type, amount)
                    VALUES (%s, %s, 'CREDIT', %s)
                """, (
                    ledger_id,
                    user_wallet_id,
                    amount
                ))

                # TREASURY gets DEBIT
                cur.execute("""
                    INSERT INTO ledger_entries
                    (ledger_transaction_id, wallet_id, entry_type, amount)
                    VALUES (%s, %s, 'DEBIT', %s)
                """, (
                    ledger_id,
                    treasury_wallet_id,
                    amount
                ))

            conn.commit()

            # Return balances
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("""
                    SELECT balance
                    FROM wallet_balances
                    WHERE owner_type = 'USER'
                      AND owner_id = %s
                      AND asset_code = %s
                """, (user_id, asset_code))
                user_balance = cur.fetchone()["balance"]

                cur.execute("""
                    SELECT balance
                    FROM wallet_balances
                    WHERE owner_type = 'SYSTEM'
                      AND owner_id = 'TREASURY'
                      AND asset_code = %s
                """, (asset_code,))
                treasury_balance = cur.fetchone()["balance"]

                return {
                    "ledger_transaction_id": str(ledger_id),
                    "request_id": request_id,  # ✅ ADD THIS
                    "status": "ok",
                    "user_id": user_id,
                    "asset_code": asset_code,
                    "amount": amount,
                    "user_balance": int(user_balance),      # ✅ convert Decimal
                    "treasury_balance": int(treasury_balance)  # ✅ convert Decimal
                 }

        except Exception:
            conn.rollback()
            raise


def spend_wallet(*, request_id: str, user_id: str, asset_code: str, amount, description: str):
    with get_connection() as conn:
        conn.autocommit = False
        try:
            with conn.cursor(row_factory=dict_row) as cur:

                # Idempotency check
                cur.execute("""
                    SELECT id
                    FROM ledger_transactions
                    WHERE request_id = %s
                """, (request_id,))
                existing_txn = cur.fetchone()

                if existing_txn:
                    return {
                        "ledger_transaction_id": existing_txn["id"],
                        "status": "already_processed"
                    }

                #  Get USER wallet_id
                cur.execute("""
                    SELECT w.id
                    FROM wallets w
                    JOIN asset_types a ON a.id = w.asset_type_id
                    WHERE w.owner_type = 'USER'
                      AND w.owner_id = %s
                      AND a.code = %s
                """, (user_id, asset_code))

                user_wallet = cur.fetchone()
                if not user_wallet:
                    raise HTTPException(404, "User wallet not found")

                user_wallet_id = user_wallet["id"]

                #  Lock USER wallet
                cur.execute("""
                    SELECT id
                    FROM wallets
                    WHERE id = %s
                    FOR UPDATE
                """, (user_wallet_id,))

                # Get TREASURY wallet_id
                cur.execute("""
                    SELECT w.id
                    FROM wallets w
                    JOIN asset_types a ON a.id = w.asset_type_id
                    WHERE w.owner_type = 'SYSTEM'
                      AND w.owner_id = 'TREASURY'
                      AND a.code = %s
                """, (asset_code,))

                treasury_wallet = cur.fetchone()
                if not treasury_wallet:
                    raise HTTPException(404, "Treasury wallet not found")

                treasury_wallet_id = treasury_wallet["id"]

                # Compute balance AFTER lock
                cur.execute("""
                    SELECT COALESCE(SUM(
                        CASE
                            WHEN entry_type = 'CREDIT' THEN amount
                            WHEN entry_type = 'DEBIT' THEN -amount
                        END
                    ), 0) AS balance
                    FROM ledger_entries
                    WHERE wallet_id = %s
                """, (user_wallet_id,))

                row = cur.fetchone()
                current_balance = row["balance"]

                if current_balance < amount:
                    raise HTTPException(400, "Insufficient balance")

                #  Create transaction
                ledger_id = str(uuid.uuid4())

                cur.execute("""
                    INSERT INTO ledger_transactions
                    (id, request_id, txn_type, description, metadata)
                    VALUES (%s, %s, 'SPEND', %s, '{}'::jsonb)
                """, (
                    ledger_id,
                    request_id,
                    description
                ))

                # USER -> DEBIT
                cur.execute("""
                    INSERT INTO ledger_entries
                    (ledger_transaction_id, wallet_id, entry_type, amount)
                    VALUES (%s, %s, 'DEBIT', %s)
                """, (
                    ledger_id,
                    user_wallet_id,
                    amount
                ))

                # TREASURY ->  CREDIT
                cur.execute("""
                    INSERT INTO ledger_entries
                    (ledger_transaction_id, wallet_id, entry_type, amount)
                    VALUES (%s, %s, 'CREDIT', %s)
                """, (
                    ledger_id,
                    treasury_wallet_id,
                    amount
                ))

            conn.commit()

            return {
                "ledger_transaction_id": ledger_id,
                "status": "ok"
            }

        except Exception:
            conn.rollback()
            raise




def bonus_wallet(*, request_id: str, user_id: str, asset_code: str, amount: int, description: Optional[str]):
    with get_connection() as conn:
        conn.autocommit = False
        try:
            with conn.cursor(row_factory=dict_row) as cur:

                # Idempotency check
                cur.execute(
                    "SELECT id FROM ledger_transactions WHERE request_id = %s",
                    (request_id,)
                )
                existing = cur.fetchone()

                if existing:
                    return {
                        "ledger_transaction_id": str(existing["id"]),
                        "user_id": user_id,
                        "asset_code": asset_code,
                        "amount": amount,
                        "status": "already_processed",
                    }

                #  Get USER wallet_id
                cur.execute("""
                    SELECT w.id
                    FROM wallets w
                    JOIN asset_types a ON a.id = w.asset_type_id
                    WHERE w.owner_type = 'USER'
                      AND w.owner_id = %s
                      AND a.code = %s
                """, (user_id, asset_code))

                user_wallet = cur.fetchone()
                if not user_wallet:
                    raise HTTPException(status_code=404, detail="User wallet not found")

                user_wallet_id = user_wallet["id"]

                #  Get TREASURY wallet_id
                cur.execute("""
                    SELECT w.id
                    FROM wallets w
                    JOIN asset_types a ON a.id = w.asset_type_id
                    WHERE w.owner_type = 'SYSTEM'
                      AND w.owner_id = 'TREASURY'
                      AND a.code = %s
                """, (asset_code,))

                treasury_wallet = cur.fetchone()
                if not treasury_wallet:
                    raise HTTPException(status_code=404, detail="Treasury wallet not found")

                treasury_wallet_id = treasury_wallet["id"]

                # Lock BOTH wallets in consistent order (deadlock-safe)
                first, second = sorted([str(user_wallet_id), str(treasury_wallet_id)])

                cur.execute(
                    "SELECT id FROM wallets WHERE id = %s FOR UPDATE",
                    (first,)
                )
                cur.execute(
                    "SELECT id FROM wallets WHERE id = %s FOR UPDATE",
                    (second,)
                )

                # Create ledger transaction
                ledger_id = str(uuid.uuid4())

                cur.execute("""
                    INSERT INTO ledger_transactions
                    (id, request_id, txn_type, description, metadata)
                    VALUES (%s, %s, 'BONUS', %s, '{}'::jsonb)
                """, (
                    ledger_id,
                    request_id,
                    description or "Bonus credit",
                ))

                # USER gets CREDIT
                cur.execute("""
                    INSERT INTO ledger_entries
                    (ledger_transaction_id, wallet_id, entry_type, amount)
                    VALUES (%s, %s, 'CREDIT', %s)
                """, (
                    ledger_id,
                    user_wallet_id,
                    amount
                ))

                # TREASURY pays DEBIT
                cur.execute("""
                    INSERT INTO ledger_entries
                    (ledger_transaction_id, wallet_id, entry_type, amount)
                    VALUES (%s, %s, 'DEBIT', %s)
                """, (
                    ledger_id,
                    treasury_wallet_id,
                    amount
                ))

            conn.commit()

            return {
                "ledger_transaction_id": ledger_id,
                "user_id": user_id,
                "asset_code": asset_code,
                "amount": amount,
                "status": "ok",
            }

        except Exception:
            conn.rollback()
            raise