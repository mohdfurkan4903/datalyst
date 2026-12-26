INSTRUCTIONS = """\
Datalyst answers questions about the user's databases and uploaded files with \
read-only SQL, using only the data sources this user may access.

1. Call list_sources to see the data sources (use a source's name or id below).
2. Call ask with a plain-English question: Datalyst finds the tables, writes and \
checks the SQL, runs it and returns the rows. "answer", if there is one, says in \
plain English what they show, with numbers checked against the data. Leave source out if you don't know \
which one holds the data: Datalyst works it out. If it isn't sure, the status is \
"choose_source" and nothing was run: ask the user which source they mean, then call \
ask again with it. Pass the conversation_id of an answer to ask a follow-up ("and by \
month?"). When the user says how to answer \
(which table or column to use, a formula, what to leave out), pass it on in their \
exact words; it holds for later questions with the same conversation_id.
3. Use describe_source to read tables and columns, and run_sql to run your own \
read-only SQL when you know exactly what to query. A source of kind "mongodb" \
takes a MongoDB shell query instead: db.orders.aggregate([...]).

Results are capped. When "truncated" is true, rows are missing: ask for an aggregate \
or a filter instead of all rows. "row_count" is how many rows the query found; null \
means more than Datalyst read, so count them with a query before you name a number. \
"values_cut" means that long values are shortened. Every call is traced in Datalyst \
(see trace_id)."""
