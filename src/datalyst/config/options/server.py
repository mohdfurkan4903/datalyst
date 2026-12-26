from datalyst.config.option_definition import Option

SYNC = (
    Option("sync", "batch_size", "Tables read from a data source in one batch."),
    Option("sync", "profile_sample_rows", "Rows sampled to profile a table."),
    Option("sync", "profile_max_age_hours", "Re-profile tables older than this."),
    Option(
        "sync", "poll_interval_seconds", "How often an idle worker checks for jobs."
    ),
    Option(
        "sync",
        "lease_seconds",
        "A job held longer than this by a stopped worker is retried.",
    ),
)

FILES = (
    Option(
        "files",
        "dir",
        "Folder where uploaded files and copies of Google Sheets and buckets are kept. The API and every worker must see the same folder.",
    ),
    Option(
        "files",
        "max_upload_mb",
        "Largest file that can be uploaded, or fetched from Google Sheets or a bucket.",
    ),
    Option(
        "files",
        "user_uploads",
        "Let every user upload their own CSV, Excel, Parquet, PDF and SQLite files, and add Google Sheets. These are private to them and to admins. Off: only admins can add, change or replace them. What is there stays, and people can still use and delete theirs.",
    ),
    Option(
        "files",
        "max_user_sources",
        "Most sources from files and Google Sheets one user can have. Admins are not limited.",
    ),
    Option(
        "files",
        "read_scans",
        "Send pictures of scanned PDF pages to the AI model that answers questions, so that it reads the tables on them. Off: Datalyst reads them itself, and no page leaves the server. The model must accept pictures.",
    ),
)

AUTH = (Option("auth", "token_minutes", "How long a sign-in lasts."),)

TRACING = (
    Option(
        "tracing",
        "enabled",
        "Record a trace of every question, query and background job (each step, AI call and database query with its timing), with the log lines written meanwhile. Users see their own traces; admins see all. Warnings and errors are kept for admins even when this is off.",
    ),
    Option(
        "tracing",
        "record_prompts",
        "Keep the full messages sent to the AI model and its replies in traces. They can include the schema, sample values, the rows of answers and the chat so far; only the user who asked and admins can see them.",
    ),
    Option("tracing", "keep_days", "Days that traces and log lines are kept."),
)

MCP = (
    Option(
        "mcp",
        "enabled",
        "Let AI tools (Claude, Cursor, VS Code and others) ask questions over MCP as the user who connected them, under that user's access rules.",
    ),
    Option(
        "mcp",
        "max_rows",
        "Most result rows sent back to an AI tool per call, to keep answers within its context window.",
    ),
    Option(
        "mcp",
        "token_max_days",
        "Longest lifetime a user can give a new access token. An app connected by signing in must also be connected again after this many days.",
    ),
    Option(
        "mcp",
        "oauth_enabled",
        "Let AI tools connect by sending the user to Datalyst to sign in and approve them (OAuth), as ChatGPT requires. Turning it off disconnects those apps; access tokens keep working.",
    ),
    Option(
        "mcp",
        "public_url",
        "The site's address as AI tools see it, such as https://datalyst.example.com. Needed only when a proxy hides it; otherwise it is read from each request.",
    ),
)
