"""Core banking operations. Each function takes a cursor (one transaction)."""
from decimal import Decimal


class BankError(Exception):
    status = 400

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class NotFound(BankError):
    status = 404


class InsufficientFunds(BankError):
    status = 422


class Conflict(BankError):
    status = 409


def create_customer(cur, full_name, email):
    cur.execute("SELECT id FROM customers WHERE email = %s", (email,))
    if cur.fetchone():
        raise Conflict("email already registered")
    cur.execute(
        "INSERT INTO customers (full_name, email) VALUES (%s, %s) "
        "RETURNING id, full_name, email, created_at",
        (full_name, email),
    )
    return cur.fetchone()


def get_customer(cur, customer_id):
    cur.execute("SELECT id, full_name, email, created_at FROM customers WHERE id = %s", (customer_id,))
    row = cur.fetchone()
    if not row:
        raise NotFound("customer not found")
    return row


def create_account(cur, customer_id, currency, initial_balance):
    get_customer(cur, customer_id)
    cur.execute(
        "INSERT INTO accounts (customer_id, currency, balance) VALUES (%s, %s, %s) "
        "RETURNING id, customer_id, currency, balance, created_at",
        (customer_id, currency, initial_balance),
    )
    account = cur.fetchone()
    return account


def get_account(cur, account_id):
    cur.execute(
        "SELECT id, customer_id, currency, balance, created_at FROM accounts WHERE id = %s",
        (account_id,),
    )
    row = cur.fetchone()
    if not row:
        raise NotFound("account not found")
    return row


def list_customer_accounts(cur, customer_id):
    get_customer(cur, customer_id)
    cur.execute(
        "SELECT id, currency, balance, created_at FROM accounts "
        "WHERE customer_id = %s ORDER BY created_at",
        (customer_id,),
    )
    return cur.fetchall()


def deposit(cur, account_id, amount):
    """Add funds: modelled as a transfer-less balance update (admin/ATM op)."""
    cur.execute(
        "UPDATE accounts SET balance = balance + %s WHERE id = %s "
        "RETURNING id, currency, balance",
        (amount, account_id),
    )
    row = cur.fetchone()
    if not row:
        raise NotFound("account not found")
    return row


def transfer(cur, idempotency_key, from_id, to_id, amount):
    """Atomically move `amount` between accounts and write the double entry.

    Single transaction: debit (guarded by balance >= amount), credit,
    transfers row, two ledger rows. Any failure rolls everything back.
    """
    if from_id == to_id:
        raise BankError("cannot transfer to the same account")

    # Idempotent replay: same key => return the original transfer, move no money.
    cur.execute(
        "SELECT id, idempotency_key, from_account, to_account, amount, status, created_at "
        "FROM transfers WHERE idempotency_key = %s",
        (idempotency_key,),
    )
    prev = cur.fetchone()
    if prev:
        if (str(prev["from_account"]), str(prev["to_account"]), Decimal(prev["amount"])) != (
            str(from_id), str(to_id), Decimal(amount)
        ):
            raise Conflict("Idempotency-Key already used with a different request")
        prev["replayed"] = True
        return prev

    cur.execute(
        # Lock both rows in a fixed (id) order so opposite transfers
        # (A->B and B->A) can never deadlock / ping-pong on retries.
        "SELECT id, currency FROM accounts WHERE id IN (%s, %s) ORDER BY id FOR UPDATE",
        (from_id, to_id),
    )
    found = {str(r["id"]): r for r in cur.fetchall()}
    if str(from_id) not in found:
        raise NotFound("source account not found")
    if str(to_id) not in found:
        raise NotFound("destination account not found")
    if found[str(from_id)]["currency"] != found[str(to_id)]["currency"]:
        raise BankError("currency mismatch between accounts")

    cur.execute(
        "UPDATE accounts SET balance = balance - %s "
        "WHERE id = %s AND balance >= %s RETURNING id",
        (amount, from_id, amount),
    )
    if not cur.fetchone():
        raise InsufficientFunds("insufficient funds")
    cur.execute("UPDATE accounts SET balance = balance + %s WHERE id = %s", (amount, to_id))

    cur.execute(
        "INSERT INTO transfers (idempotency_key, from_account, to_account, amount, status) "
        "VALUES (%s, %s, %s, %s, 'COMPLETED') "
        "RETURNING id, idempotency_key, from_account, to_account, amount, status, created_at",
        (idempotency_key, from_id, to_id, amount),
    )
    t = cur.fetchone()
    cur.execute(
        "INSERT INTO ledger_entries (transfer_id, account_id, amount) "
        "VALUES (%s, %s, %s), (%s, %s, %s)",
        (t["id"], from_id, -Decimal(amount), t["id"], to_id, amount),
    )
    return t


def get_transfer(cur, transfer_id):
    cur.execute(
        "SELECT id, idempotency_key, from_account, to_account, amount, status, created_at "
        "FROM transfers WHERE id = %s",
        (transfer_id,),
    )
    row = cur.fetchone()
    if not row:
        raise NotFound("transfer not found")
    return row


def account_history(cur, account_id, limit):
    get_account(cur, account_id)
    cur.execute(
        "SELECT id, transfer_id, amount, created_at FROM ledger_entries "
        "WHERE account_id = %s ORDER BY created_at DESC LIMIT %s",
        (account_id, limit),
    )
    return cur.fetchall()
