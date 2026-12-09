-- Run after every test (database: bank). Every "must be 0" query should return 0 rows / 0.

-- 1) No negative balances                          (must be 0)
SELECT count(*) AS negative_balances FROM accounts WHERE balance < 0;

-- 2) Double entry: all ledger amounts cancel out   (must be 0)
SELECT coalesce(sum(amount), 0) AS ledger_net FROM ledger_entries;

-- 3) Every transfer has exactly 2 ledger entries   (must return no rows)
SELECT t.id, count(l.id) AS entries
FROM transfers t LEFT JOIN ledger_entries l ON l.transfer_id = t.id
GROUP BY t.id HAVING count(l.id) <> 2;

-- 4) No duplicate idempotency keys                 (must return no rows)
SELECT idempotency_key, count(*) FROM transfers GROUP BY 1 HAVING count(*) > 1;

-- 5) balance = initial + ledger, for load-test accounts (must return no rows)
--    Change 10000 if you seeded with a different --balance.
SELECT a.id, a.balance, 10000 + coalesce(sum(l.amount), 0) AS expected
FROM accounts a
JOIN customers c ON c.id = a.customer_id
LEFT JOIN ledger_entries l ON l.account_id = a.id
WHERE c.email LIKE 'lt-%@example.com'
GROUP BY a.id, a.balance
HAVING a.balance <> 10000 + coalesce(sum(l.amount), 0);

-- Info: transfers by status
SELECT status, count(*) FROM transfers GROUP BY status;
