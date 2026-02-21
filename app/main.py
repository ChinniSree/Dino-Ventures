from fastapi import FastAPI, HTTPException
from app.schemas import TopUpRequest, TxnResponse, SpendRequest, BonusRequest
from app.db import get_connection
import uuid
from app.wallet_service import topup_wallet
from app.wallet_service import spend_wallet
from app.wallet_service import bonus_wallet
from decimal import Decimal
from psycopg.rows import dict_row



app = FastAPI()


@app.get("/health")
def health_check():
    return {"status": "ok"}

@app.post("/wallets/topup", response_model=TxnResponse)
def topup(req: TopUpRequest):
    try:
        row = topup_wallet(
            request_id=req.request_id,
            user_id=req.user_id,
            asset_code=req.asset_code,
            amount=req.amount,
            description=req.description or "Wallet top-up",
        )
        return row
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    



@app.post("/wallets/spend")
def spend(req: SpendRequest):
    return spend_wallet(
        request_id=req.request_id,
        user_id=req.user_id,
        asset_code=req.asset_code,
        amount=req.amount,
        description=req.description
    )




@app.post("/wallets/bonus")
def bonus(req: BonusRequest):
    return bonus_wallet(
        request_id=req.request_id,
        user_id=req.user_id,
        asset_code=req.asset_code,
        amount=req.amount,
        description=req.description
    )

@app.get("/wallets/{user_id}/balance")
def get_balance(user_id: str, asset: str):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT balance
                FROM wallet_balances
                WHERE owner_type = 'USER'
                  AND owner_id = %s
                  AND asset_code = %s
            """, (user_id, asset))

            row = cur.fetchone()

            if not row:
                raise HTTPException(status_code=404, detail="Wallet not found")

            return {
                "user_id": user_id,
                "asset_code": asset,
                "balance": row["balance"]
            }
        


@app.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: str):
    with get_connection() as conn:
        with conn.cursor() as cur:

            # Getting main transaction
            cur.execute("""
                SELECT id, request_id, txn_type, description, created_at
                FROM ledger_transactions
                WHERE id = %s
            """, (transaction_id,))

            txn = cur.fetchone()

            if not txn:
                raise HTTPException(status_code=404, detail="Transaction not found")

            # Getting ledger entries (debit + credit)
            cur.execute("""
                SELECT 
                    le.entry_type,
                    le.amount,
                    w.owner_type,
                    w.owner_id,
                    at.code AS asset_code
                FROM ledger_entries le
                JOIN wallets w ON w.id = le.wallet_id
                JOIN asset_types at ON at.id = w.asset_type_id
                WHERE le.ledger_transaction_id = %s
                ORDER BY le.entry_type
            """, (transaction_id,))

            entries = cur.fetchall()

    return {
        "transaction_id": txn["id"],
        "request_id": txn["request_id"],
        "txn_type": txn["txn_type"],
        "description": txn["description"],
        "created_at": txn["created_at"],
        "entries": entries
    }