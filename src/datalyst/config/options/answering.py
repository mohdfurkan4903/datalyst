from datalyst.config.option_definition import Option

AGENT = (
    Option(
        "agent", "max_attempts", "Attempts to write a working query before giving up."
    ),
    Option(
        "agent",
        "rewrite_question",
        "Rewrite follow-up questions into stand-alone ones before searching.",
    ),
)

ANSWERS = (
    Option(
        "answers",
        "in_words",
        "Also say in plain English what an answer shows. For this, the rows of the "
        "answer are sent to the AI model, unless the privacy choice of a source "
        "forbids it. Off, answers are shown as numbers, tables and charts only.",
    ),
)

RETRIEVAL = (
    Option(
        "retrieval",
        "search_above_tables",
        "Search for relevant tables only when a source has more tables than this.",
    ),
    Option("retrieval", "top_k", "Tables sent to the model per question."),
    Option("retrieval", "max_tables", "Upper limit of tables after adding join paths."),
    Option("retrieval", "candidates", "Candidate tables considered by search."),
    Option(
        "retrieval",
        "select_above",
        "Let the model pick tables when there are more candidates than this.",
    ),
)

QUERY = (
    Option(
        "query", "timeout_seconds", "Statement timeout for queries on data sources."
    ),
    Option("query", "max_rows", "Most rows returned by one query."),
    Option(
        "query",
        "pool_min_size",
        "Connections kept open per data source. PostgreSQL only.",
    ),
    Option("query", "pool_max_size", "Most connections per data source and process."),
    Option(
        "query",
        "sample_values",
        "PostgreSQL only: until a table is profiled, show the model example values "
        "from the database's own statistics.",
    ),
)

MEMORY = (
    Option(
        "memory",
        "enabled",
        "Remember earlier questions in a chat and what each user asked to be remembered.",
    ),
    Option(
        "memory",
        "learn",
        'Let the assistant save definitions and preferences users state in a chat (for example "remember that revenue means paid orders").',
    ),
    Option(
        "memory",
        "turns",
        "Earlier questions of a chat the assistant sees when answering a follow-up. Instructions on how to answer are always kept.",
    ),
    Option("memory", "max_items", "Most long-term memories kept per user."),
)
