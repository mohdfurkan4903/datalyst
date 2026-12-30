"""What gives wrong numbers in this database without an error, for the AI model."""

GUIDE = """\
- Decimal columns cut the result of a division to their own decimals. For shares, \
averages per something and percentages, divide toFloat64(total) by toFloat64(count).
- dateDiff('day', a, b) counts the midnights passed, not the time between. For full \
days use age('day', a, b), and for parts of days dateDiff('second', a, b) / 86400.
- lagInFrame gives 0 or the year 1970 where there is no earlier row. Write \
lagInFrame(toNullable(column)), which gives NULL there."""
