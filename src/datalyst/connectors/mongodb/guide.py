GUIDE = """\
- Write it as one MongoDB shell query: db.orders.aggregate([ ... ]). Only plain \
values are read: no variables, no functions, no JavaScript.
- The tables are collections and the columns are their fields. A name with dots is a \
field inside an object (address.city). "in items[]" after a type means the field is \
inside the list items: $unwind "$items" before grouping or summing by it.
- A misspelled field gives no error, only empty answers: use names exactly as listed.
- Compare "date" fields with ISODate("2025-01-31") and "objectId" fields with \
ObjectId("..."), never with a text.
- $lookup gives a list: $unwind it, with preserveNullAndEmptyArrays: true when rows \
without a match must stay.
- End with $project: give each result column a clear name, and leave out _id \
({ _id: 0 }) unless it is asked for."""
