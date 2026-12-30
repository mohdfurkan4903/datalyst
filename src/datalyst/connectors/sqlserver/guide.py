"""What gives wrong numbers in this database without an error, for the AI model."""

GUIDE = """\
- Whole numbers lose their decimals: 1 / 3 is 0 and the AVG of 1 and 2 is 1. \
Multiply by 1.0 first: AVG(1.0 * column), 1.0 * a / b.
- How long something took, such as from order to delivery: \
DATEDIFF_BIG(second, start, end) / 86400.0 days, with FLOOR for full days. \
DATEDIFF(day, start, end) counts the midnights passed, and with hour the full hours. To \
filter by age, compare the column with DATEADD(day, -180, SYSDATETIME()) instead.
- A median is SELECT DISTINCT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY value) \
OVER () from a subquery with one row for each value, without GROUP BY. For one \
median per group, use OVER (PARTITION BY group)."""
