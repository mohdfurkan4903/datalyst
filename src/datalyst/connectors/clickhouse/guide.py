"""What gives wrong numbers in this database without an error, for the AI model."""

GUIDE = """\
- Decimal columns cut the result of a division to their own decimals. For shares, \
averages per something and percentages, divide toFloat64(total) by toFloat64(count).
- Days between two columns or rows: age('day', start, end) for full days, \
dateDiff('second', start, end) / 86400 with parts of days. Not \
dateDiff('day', start, end): it counts the midnights passed. To filter by age, compare \
the column with now() - INTERVAL 180 DAY.
- The row before is lagInFrame(toNullable(column)) OVER (...). The row after is \
leadInFrame(toNullable(column)) OVER (... ROWS BETWEEN UNBOUNDED PRECEDING AND \
UNBOUNDED FOLLOWING). Without toNullable, or without these rows for leadInFrame, they \
give 0 or the year 1970 instead of NULL or the value."""
