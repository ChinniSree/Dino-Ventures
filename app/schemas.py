from pydantic import BaseModel, Field
from typing import Optional
from decimal import Decimal


class TopUpRequest(BaseModel):
    request_id: str
    user_id: str
    asset_code: str = "GOLD"
    amount: int = Field(..., gt=0)
    description: Optional[str] = None


class SpendRequest(BaseModel):
    request_id: str
    user_id: str
    asset_code: str
    amount: Decimal
    description: str


class BonusRequest(BaseModel):
    request_id: str
    user_id: str
    asset_code: str
    amount: int
    description: Optional[str] = None


class TxnResponse(BaseModel):
    ledger_transaction_id: str
    request_id: str
    user_id: str
    asset_code: str
    amount: int
    user_balance: int
    treasury_balance: int
    status: Optional[str] = None