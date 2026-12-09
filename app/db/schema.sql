-- Banking Transfer System | CockroachDB v23.1
CREATE TABLE customers (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  full_name STRING NOT NULL,
  email STRING NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE accounts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id UUID NOT NULL REFERENCES customers(id),
  currency STRING(3) NOT NULL DEFAULT 'USD',
  balance DECIMAL(19,4) NOT NULL DEFAULT 0 CHECK (balance >= 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  INDEX (customer_id)
);

CREATE TABLE transfers (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  idempotency_key UUID NOT NULL UNIQUE,
  from_account UUID NOT NULL REFERENCES accounts(id),
  to_account UUID NOT NULL REFERENCES accounts(id),
  amount DECIMAL(19,4) NOT NULL CHECK (amount > 0),
  status STRING NOT NULL DEFAULT 'COMPLETED'
    CHECK (status IN ('PENDING','COMPLETED','FAILED')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (from_account <> to_account),
  INDEX (from_account, created_at DESC),
  INDEX (to_account, created_at DESC)
);

CREATE TABLE ledger_entries (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  transfer_id UUID NOT NULL REFERENCES transfers(id),
  account_id UUID NOT NULL REFERENCES accounts(id),
  amount DECIMAL(19,4) NOT NULL, -- negative = debit, positive = credit
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  INDEX (transfer_id),
  INDEX (account_id, created_at DESC)
);
