-- Monthly billing report
-- Produces one row per customer account for the reporting month with usage,
-- invoiced revenue, credits and outstanding balance. Used by Finance for
-- month-end close and by Customer Success for renewal reviews.
--
-- Parameters: :report_month (first day of the month, e.g. '2026-11-01')

WITH month_bounds AS (
    SELECT
        CAST(:report_month AS DATE)                          AS month_start,
        (CAST(:report_month AS DATE) + INTERVAL '1 month')   AS month_end
),

usage_by_account AS (
    SELECT
        u.account_id,
        SUM(u.compute_hours)          AS compute_hours,
        SUM(u.storage_gb_days) / 30.0 AS avg_storage_gb,
        SUM(u.api_calls)              AS api_calls
    FROM usage_events u
    JOIN month_bounds m
      ON u.event_time >= m.month_start
     AND u.event_time <  m.month_end
    GROUP BY u.account_id
),

invoiced AS (
    SELECT
        i.account_id,
        SUM(i.amount_cents)  / 100.0 AS invoiced_amount,
        SUM(i.tax_cents)     / 100.0 AS tax_amount,
        COUNT(*)                     AS invoice_count
    FROM invoices i
    JOIN month_bounds m
      ON i.issued_on >= m.month_start
     AND i.issued_on <  m.month_end
    WHERE i.status <> 'void'
    GROUP BY i.account_id
),

credits AS (
    SELECT
        c.account_id,
        SUM(c.amount_cents) / 100.0 AS credit_amount
    FROM account_credits c
    JOIN month_bounds m
      ON c.applied_on >= m.month_start
     AND c.applied_on <  m.month_end
    GROUP BY c.account_id
),

payments AS (
    SELECT
        p.account_id,
        SUM(p.amount_cents) / 100.0 AS paid_amount
    FROM payments p
    JOIN month_bounds m
      ON p.settled_on >= m.month_start
     AND p.settled_on <  m.month_end
    WHERE p.status = 'settled'
    GROUP BY p.account_id
)

SELECT
    a.account_id,
    a.account_name,
    a.plan_tier,
    a.billing_currency,
    COALESCE(u.compute_hours, 0)    AS compute_hours,
    COALESCE(u.avg_storage_gb, 0)   AS avg_storage_gb,
    COALESCE(u.api_calls, 0)        AS api_calls,
    COALESCE(i.invoiced_amount, 0)  AS invoiced_amount,
    COALESCE(i.tax_amount, 0)       AS tax_amount,
    COALESCE(c.credit_amount, 0)    AS credit_amount,
    COALESCE(p.paid_amount, 0)      AS paid_amount,
    COALESCE(i.invoiced_amount, 0)
      - COALESCE(c.credit_amount, 0)
      - COALESCE(p.paid_amount, 0)  AS outstanding_balance
FROM accounts a
LEFT JOIN usage_by_account u ON u.account_id = a.account_id
LEFT JOIN invoiced         i ON i.account_id = a.account_id
LEFT JOIN credits          c ON c.account_id = a.account_id
LEFT JOIN payments         p ON p.account_id = a.account_id
WHERE a.status IN ('active', 'past_due')
-- TODO: convert non-INR currencies using the month-end FX table before summing in the finance rollup
ORDER BY outstanding_balance DESC, a.account_name;
