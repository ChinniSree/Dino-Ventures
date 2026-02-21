# Dino Ventures – Internal Wallet Service
Backend Engineer 



##  Overview


This project implements a high-integrity, ledger-based wallet service for a closed-loop credit system (eg : gaming credits or loyalty points).

The system supports:

- Wallet Top-up (Purchase)
- Bonus / Incentive Credits
- Spend / Purchase within the application
- Balance queries

The design prioritizes:

- Data integrity
- Idempotency
- Concurrency safety
- Auditability

Balances are never directly mutated. Instead, they are derived from a double-entry ledger.

---
## Project Structure
```
DINO_ASSIGNMENT/
├── app/
│   ├── main.py                # API routes and FastAPI app setup
│   ├── wallet_service.py      # Transaction logic(topup, bonus, spend)
│   ├── schemas.py             # Request/Response models (Pydantic)
│   └── db.py                  # Database connection helper
│
├── sql/
│   ├── 001_schema.sql         # Tables, constraints, indexes
│   └── 002_seed.sql           # Pre-seeded data (users, wallets, treasury)
│
├── docker-compose.yml         # One-command setup (PostgreSQL + API)
└── README.md                  # This file
```

---

##  Quick Start

### Option 1: Docker (Recommended)

```bash
# Clone and navigate to project
cd DINO_ASSIGNMENT

# Start everything (PostgreSQL + API + seed data)
docker-compose up --build

# API is live at:
# http://localhost:8000
# http://localhost:8000/docs (Interactive API documentation)
```

The database is created, seeded and the API is ready to use.

---


### Option 2: Local Setup (Without Docker)

**Prerequisites**: Python 3.9+, PostgreSQL 14+

#### Step 1: Setup PostgreSQL

```bash
# Start PostgreSQL
brew services start postgresql  # macOS
# or
sudo systemctl start postgresql # Linux

# Create database and user
psql -U postgres <<EOF
CREATE USER wallet WITH PASSWORD 'wallet';
CREATE DATABASE walletdb OWNER wallet;
GRANT ALL PRIVILEGES ON DATABASE walletdb TO wallet;
EOF
```

#### Step 2: Run Schema and Seed Data

```bash
# Create tables
psql -U wallet -d wallet_db -f sql/001_schema.sql

# Insert seed data
psql -U wallet -d wallet_db -f sql/002_seed.sql
```

#### Step 3: Install Dependencies and Start API

```bash
# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install fastapi uvicorn psycopg python-dotenv

# Set database URL
export DATABASE_URL="postgresql://wallet:wallet@localhost:5433/walletdb"

# Start the API
uvicorn app.main:app --reload --port 8000
```

Visit http://localhost:8000/docs to test the API.

---

#  API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/wallets/topup` | Top up a user wallet (user purchases credits) |
| `POST` | `/wallets/bonus` | Issue bonus credits to a user |
| `POST` | `/wallets/spend` | Spend credits for an in-app purchase |
| `GET`  | `/wallets/{user_id}/balance` | Get user wallet balance (computed from ledger) |
| `GET`  | `/transactions/{transaction_id}` | Get transaction details and ledger entries |
| `GET`  | `/health` | Health check endpoint |



#  Technology Stack & Design Choices

###  Python + FastAPI
- Modern, high-performance web framework
- Automatic OpenAPI / Swagger documentation
- Strong request/response validation using Pydantic
- Clean separation between routing and business logic

FastAPI was chosen for its simplicity, performance and excellent developer experience, making it well-suited for building robust APIs quickly.

---

### PostgreSQL
- Full ACID transaction support (critical for financial-style systems)
- Row-level locking via `SELECT ... FOR UPDATE` to prevent race conditions.
- Strong constraint enforcement (UNIQUE, CHECK, FK)
- Reliable handling of concurrent transactions.

PostgreSQL ensures that wallet operations remain consistent even under concurrent access.

---

###  Docker
- Reproducible development environment.
- Isolated database and API service/.
- Easy setup for reviewers and deployment.

---

### Why These Choices?

- **Correctness First**: Financial-style systems require strong consistency guarantees.
- **Concurrency Safety**: PostgreSQL’s transactional and locking features prevent double-spending and race conditions.
- **Auditability**: The relational model naturally supports ledger-based accounting.
- **Developer Experience**: FastAPI’s auto-generated documentation and type validation reduce bugs and improve clarity.



# Architecture: Double-Entry Ledger

Instead of simply updating a `balance` column, every financial event creates **two ledger entries**:

```
Example: User buys 100 Gold Coins
----------------------------------
DEBIT  Treasury wallet   100  (treasury gives away coins)
CREDIT User wallet        100  (user receives coins)

Example: User spends 30 Gold Coins
------------------------------------
DEBIT  User wallet        30  (user spends coins)
CREDIT Treasury wallet    30  (treasury receives back)
```

### Benefits:
- **Complete audit trail** — every credit/debit is permanent. 
- **Balances can be recomputed** from scratch: `SUM(credits) - SUM(debits)`  
- **The balance column is a cache**, cross-checked on every read.
- **Corrections via reversal entries**, never by editing existing records.  

### Database Schema:

```
asset_types          ← "Gold Coins", "Diamonds", "Loyalty Points"
accounts             ← Users and system accounts (Treasury)
wallets              ← One per (account, asset_type) pair
transactions         ← One business event (topup, bonus, spend)
ledger_entries       ← Two rows per transaction (debit + credit)
```

---

#  Concurrency Strategy

## Problem: Race Conditions

Without proper locking, two concurrent requests can corrupt balances:

```
Time → T1 reads balance=100     T2 reads balance=100
       T1 spends 80             T2 spends 80
       T1 commits balance=20    T2 commits balance=20 - WRONG! Should reject T2.

```


If wallet rows are not locked, concurrent transactions can both read the same balance and allow double spending.

---

## Solution: Row-Level Locking

All wallet mutations execute inside a single database transaction and lock the relevant wallet rows using PostgreSQL’s:

```sql
SELECT id
FROM wallets
WHERE id = %s
FOR UPDATE;
```

#### This ensures:

- The first transaction acquires a row lock.
- The second transaction blocks until the first commits or rolls back.
- The second transaction then re-checks the updated balance before proceeding.
- This effectively serializes concurrent writes and prevents double spending.


##  Deadlock Avoidance

When a transaction involves **two wallets** (e.g USER and TREASURY), both wallet rows must be locked.

To prevent deadlocks, wallets are always locked in a consistent, sorted order:

```python
first, second = sorted([user_wallet_id, treasury_wallet_id])

cur.execute(
    "SELECT id FROM wallets WHERE id = %s FOR UPDATE",
    (first,)
)

cur.execute(
    "SELECT id FROM wallets WHERE id = %s FOR UPDATE",
    (second,)
)
```

# Idempotency Strategy

Every mutation endpoint (`topup`, `bonus`, `spend`) requires a unique `request_id`.

The `ledger_transactions` table enforces:
UNIQUE(request_id) this guarantees that duplicate inserts are rejected at the database level.


---

## How It Works

1. **If request_id does not exist**  
   - A new transaction is created  
   - Ledger entries are inserted  
   - Balance is updated  

2. **If request_id already exists**  
   - No new ledger entries are created  
   - The original transaction is returned  
   - Balance remains unchanged  

---

## Implementation 

```python
cur.execute(
    "SELECT id FROM ledger_transactions WHERE request_id = %s",
    (request_id,)
)

existing = cur.fetchone()

if existing:
    return {
        "ledger_transaction_id": existing["id"],
        "status": "already_processed"
    }

```

### Why This Matters : 
 Network failures are common.
#### Without idempotency:
- Client retries after timeout -> Double charge
- Same request processed twice -> Duplicate ledger entries
- Balance corruption
#### With idempotency:
- Client retries with the same request_id
- The original transaction is returned
- No duplicate writes occur
- Balance remains correct

### This ensures safe retries under unreliable network conditions.




#  Testing the System

All endpoints can be tested via:

- Swagger UI: http://localhost:8000/docs
- curl
- Postman



## Test 1 — Idempotency (Critical)

Sending the same `request_id` twice.

```bash
curl -X POST http://localhost:8000/wallets/topup \
  -H "Content-Type: application/json" \
  -d '{
        "request_id":"test-topup-001",
        "user_id":"user_1",
        "asset_code":"GOLD",
        "amount":100,
        "description":"Test topup"
      }'

```

Run the exact same command again.
### Expected Result
- First request - "status": "ok"
- Second request - "status": "already_processed".
- Balance increases only once and no duplicate ledger entries.


## Test 2 — Insufficient Balance

Attempt to spend more than available:

```bash
curl -X POST http://localhost:8000/wallets/spend \
  -H "Content-Type: application/json" \
  -d '{
        "request_id":"test-spend-001",
        "user_id":"user_1",
        "asset_code":"GOLD",
        "amount":999999,
        "description":"Overspend test"
      }'
```
### Expected Results: 
```bash
400 Bad Request
{
  "detail": "Insufficient balance"
}

```
## Test 3 — Balance Verification
```bash
curl "http://localhost:8000/wallets/user_1/balance?asset=GOLD"
```

### Expected format: 
```bash
{
  "user_id": "user_1",
  "asset_code": "GOLD",
  "balance": 1100
}
```
Balance is always computed from the ledger view (wallet_balances).


## Test 4 — Concurrency Safety (Advanced)

If user has 500 credits:
Open two terminals.
- Terminal 1:
```bash
curl -X POST http://localhost:8000/wallets/spend \
  -H "Content-Type: application/json" \
  -d '{
        "request_id":"concurrent-1",
        "user_id":"user_1",
        "asset_code":"GOLD",
        "amount":450,
        "description":"Concurrent test"
      }'
```
- Terminal 2 (immediately):

```bash 
curl -X POST http://localhost:8000/wallets/spend \
  -H "Content-Type: application/json" \
  -d '{
        "request_id":"concurrent-2",
        "user_id":"user_1",
        "asset_code":"GOLD",
        "amount":450,
        "description":"Concurrent test"
      }'
```
### Expected Result
- One request succeeds (status: ok)
- Second request fails (Insufficient balance)
- No negative balance.
- No deadlock



---

#  Seeded Data

After running `002_seed.sql`, the database contains:

## Asset Types

| Code | Name |
|------|------|
| GOLD | Gold Coins |
| DIAMOND | Diamonds |
| LOYALTY | Loyalty Points |



## Initial Wallet Balances

| Owner      | Type   | GOLD Balance |
|------------|--------|--------------|
| user_1     | USER   | 1000         |
| user_2     | USER   | 500          |
| TREASURY   | SYSTEM | -1500        |
| REVENUE    | SYSTEM | 0            |

Treasury balance becomes negative because it represents total credits issued to users. All balances are derived from ledger entries (double-entry system).


#  Troubleshooting

Below are common issues and how to resolve them when running the Wallet Ledger System.

---

## 1. Database Connection Error

**Error Example:**
```
psycopg.OperationalError: connection refused
```

### Possible Causes:
- PostgreSQL is not running.
- Docker container is not started.
- Incorrect `DATABASE_URL`

### Fix:

If using Docker:
```bash
docker compose up -d
docker ps
```

If running PostgreSQL locally:
```bash
brew services start postgresql   # macOS
# or
sudo systemctl start postgresql  # Linux
```

Verify your `.env` file contains the correct connection string:
```bash
DATABASE_URL=postgresql://wallet:wallet@localhost:5433/walletdb
```

---

## 2. `Relation already exists` When Running Schema

**Error Example:**
```
ERROR: relation "wallets" already exists
```

### Cause:
The schema has already been applied.

### Fix Options:

Option A — Skip re-running schema.

Option B — Fully reset the database:
```bash
docker compose down -v
docker compose up -d
```

Then re-run:
```bash
psql -f sql/001_schema.sql
psql -f sql/002_seed.sql
```

---

## 3. Duplicate Ledger Entries / Idempotency Issues

If a balance increases twice for the same `request_id`:

### Verify the uniqueness constraint exists:

```sql
SELECT conname
FROM pg_constraint
WHERE conname = 'unique_tx_wallet';
```

If missing create it:

```sql
ALTER TABLE ledger_entries
ADD CONSTRAINT unique_tx_wallet
UNIQUE (ledger_transaction_id, wallet_id);
```

This prevents duplicate debit/credit entries for the same transaction.

---

## 4. FastAPI ResponseValidationError

**Error Example:**
```
fastapi.exceptions.ResponseValidationError
```

### Cause:
The response returned from the service does not match the `TxnResponse` model.

### Fix:
Ensure:
- `ledger_transaction_id` is returned as a string.
- All required fields (`request_id`, `user_id`, `asset_code` etc) are present.
- Optional fields have defaults.

---

## 5. Concurrency Test Returns Two Successes

If running concurrent spend requests and both succeed:

Check the wallet balance first.

If the wallet has enough funds for both transactions, both should succeed.

To properly test concurrency safety:
- Use an amount large enough that the second transaction should fail.

Example:
If balance = 500, run two concurrent spends of 450.

Expected:
- One succeeds
- One fails with `"Insufficient balance"`

---

## 6. LibreSSL Warning on macOS

Warning example:
```
NotOpenSSLWarning: urllib3 v2 only supports OpenSSL 1.1.1+
```

This warning is harmless and does not affect the API functionality.
It can be safely ignored.

---

## 7. Port 8000 Already in Use

If the server fails to start:

```
Address already in use
```

Find the process:
```bash
lsof -i :8000
```

Kill it:
```bash
kill -9 <PID>
```

Restart the API:
```bash
uvicorn app.main:app --reload
```

---

# Clean Reset Procedure

If the system behaves unexpectedly, perform a full reset:

```bash
docker compose down -v
docker compose up -d

psql -f sql/001_schema.sql
psql -f sql/002_seed.sql

uvicorn app.main:app --reload
```

This guarantees a clean database state.

##  Live Deployment

The service is deployed on Railway:

Base URL:
https://dino-ventures-production.up.railway.app

Swagger Docs:
https://dino-ventures-production.up.railway.app/docs

### Example Endpoints

Get Balance:
GET /wallets/{user_id}/balance?asset=GOLD

Top-Up:
POST /wallets/topup

Spend:
POST /wallets/spend

Bonus:
POST /wallets/bonus

Note:
The root path (/) is not defined and will return 404.
Please use the documented endpoints or Swagger UI.



##  Production Testing

The live deployment was tested for:

- Idempotent top-ups
- Insufficient balance validation
- Double-entry ledger integrity
- Transaction persistence in Postgres.