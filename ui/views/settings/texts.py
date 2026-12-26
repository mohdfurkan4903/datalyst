"""Which options are shown where, and in which words."""

MAIN_SECTIONS = ("llm", "answers", "embeddings")
ADVANCED_SECTIONS = {
    "Answers": ("agent", "retrieval", "query"),
    "Data": ("describe", "sync", "files"),
    "Features": ("voice", "reading", "memory", "mcp"),
    "Security and records": ("auth", "tracing"),
}
TITLES = {
    "llm": "Model",
    "answers": "Answers",
    "embeddings": "Search by meaning",
    "agent": "Writing queries",
    "retrieval": "Finding tables",
    "query": "Running queries",
    "describe": "Table descriptions",
    "sync": "Background worker",
    "files": "Uploads",
    "voice": "Voice",
    "reading": "Reading aloud",
    "memory": "Memory",
    "mcp": "AI tools",
    "auth": "Sign-in",
    "tracing": "Activity records",
}
ABOUT = {
    "llm": "The AI model that answers questions.",
    "embeddings": "Optional. Helps find the right tables in a large database, also "
    "when a question uses other words than the table names.",
    "agent": "How Datalyst turns a question into a query.",
    "retrieval": "How the tables for a question are chosen in a large database.",
    "query": "Limits that protect your databases.",
    "describe": "Datalyst describes tables and columns so questions find them. A "
    "cheaper model can do this work.",
    "sync": "Keeps what Datalyst knows about your databases up to date.",
    "files": "Files people upload to ask about.",
    "voice": "Asking by speaking. Needs a speech-to-text provider.",
    "reading": "The voice that reads answers aloud. It runs on your server, so the text "
    "of an answer goes nowhere else.",
    "memory": "What Datalyst remembers within a chat and about each person.",
    "mcp": "Let Claude, ChatGPT and other AI tools ask Datalyst.",
    "auth": "How long people stay signed in.",
    "tracing": "What is kept for the Activity page.",
}
LABELS = {
    "answers.in_words": "Answer in plain English",
    "provider": "Provider",
    "model": "Model",
    "api_key": "API key",
    "base_url": "Server address",
    "llm.temperature": "Temperature (0 is most consistent)",
    "llm.timeout_seconds": "Time limit for one call (seconds)",
    "llm.max_retries": "Retries after a failed call",
    "describe.enabled": "Describe tables and columns with AI",
    "describe.sample_rows": "Sample rows sent per table",
    "embeddings.columns": "Also search by column (more accurate, uses more calls)",
    "agent.max_attempts": "Attempts to write a working query",
    "agent.rewrite_question": "Complete follow-up questions before answering",
    "retrieval.search_above_tables": "Search only above this many tables",
    "retrieval.top_k": "Tables per question",
    "retrieval.max_tables": "Most tables, with those that join them",
    "retrieval.candidates": "Tables considered by the search",
    "retrieval.select_above": "Let the AI choose above this many",
    "query.timeout_seconds": "Time limit for a query (seconds)",
    "query.max_rows": "Most rows returned",
    "query.pool_min_size": "Connections kept open",
    "query.pool_max_size": "Most connections per database",
    "query.sample_values": "Show the AI example values of columns",
    "sync.batch_size": "Tables read at a time",
    "sync.profile_sample_rows": "Rows sampled per table",
    "sync.profile_max_age_hours": "Sample again after (hours)",
    "sync.poll_interval_seconds": "Look for work every (seconds)",
    "sync.lease_seconds": "Retry stuck work after (seconds)",
    "memory.enabled": "Remember chats and preferences",
    "memory.learn": "Learn from what people say in a chat",
    "memory.turns": "Earlier questions used for a follow-up",
    "memory.max_items": "Most memories per person",
    "voice.enabled": "Let people speak their questions",
    "voice.language": "Language spoken (such as en or hi)",
    "reading.enabled": "Read with a natural voice",
    "reading.url": "Address of the voice service",
    "reading.speaker": "Speaker",
    "files.dir": "Folder on the server",
    "files.max_upload_mb": "Largest upload (MB)",
    "files.user_uploads": "Let users upload files",
    "files.max_user_sources": "Most uploads per user",
    "files.read_scans": "Read scanned PDFs with the AI model",
    "auth.token_minutes": "Stay signed in for (minutes)",
    "tracing.enabled": "Record how questions are answered",
    "tracing.record_prompts": "Keep the messages sent to the AI",
    "tracing.keep_days": "Keep for (days)",
    "mcp.enabled": "Let AI tools connect",
    "mcp.max_rows": "Most rows sent to a tool",
    "mcp.token_max_days": "Longest token lifetime (days)",
    "mcp.oauth_enabled": "Connect by signing in (OAuth)",
    "mcp.public_url": "Public address of Datalyst",
}
# They have good defaults.
UNDER_MORE_OPTIONS = {
    "llm.temperature",
    "llm.timeout_seconds",
    "llm.max_retries",
    "embeddings.columns",
}


def label_of(option: dict) -> str:
    return (
        LABELS.get(option.get("name", ""))
        or LABELS.get(option["key"])
        or option["key"].replace("_", " ").capitalize()
    )
