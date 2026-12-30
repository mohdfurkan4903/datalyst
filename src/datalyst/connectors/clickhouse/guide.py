"""What gives wrong numbers in this database without an error, for the AI model."""

GUIDE = """\
- Decimal columns cut the result of a division to their own decimals. For shares, \
averages per something and percentages, divide toFloat64(total) by toFloat64(count).
- How long something took, such as from order to delivery: age('day', start, end) for \
full days, or dateDiff('second', start, end) / 86400 with parts of days. \
dateDiff('day', start, end) counts the midnights passed. To filter by age, compare the \
column with now() - INTERVAL 180 DAY instead.
- lagInFrame gives 0 or the year 1970 where there is no earlier row. Write \
lagInFrame(toNullable(column)), which gives NULL there."""
