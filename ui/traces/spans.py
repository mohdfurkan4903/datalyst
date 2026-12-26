"""What a recorded span stands for, in words. Its attributes have the names of the
OpenTelemetry conventions, or start with ``datalyst.``"""

OPERATIONS = {"question": "Question", "query": "Query", "job": "Background job"}
STEP_LABELS = {
    "question": "Question",
    "query": "Query",
    "remember": "Check for things to remember",
    "agent rewrite": "Rewrite the question",
    "agent retrieve": "Find the relevant tables",
    "agent select": "Pick the tables",
    "agent generate": "Write the query",
    "agent validate": "Check the query",
    "agent execute": "Run the query",
    "put_in_words": "Say what the result shows",
    "agent heal": "Re-read changed tables",
}
JOB_PREFIX = "job "


def is_ai_call(span: dict) -> bool:
    return "gen_ai.operation.name" in attributes_of(span)


def is_database_query(span: dict) -> bool:
    return "db.query.text" in attributes_of(span)


def attributes_of(span: dict) -> dict:
    return span.get("attributes", {})


def span_kind(span: dict) -> str:
    """One of the kinds that have a color in the timeline."""
    if span.get("status") == "error":
        return "Error"
    if is_ai_call(span):
        return "AI call"
    if is_database_query(span):
        return "Database query"
    if "datalyst.operation" in attributes_of(span):
        return "Operation"
    return "Step"


def step_label(span: dict) -> str:
    name = span["name"]
    attributes = attributes_of(span)
    if is_ai_call(span):
        model = attributes.get("gen_ai.request.model") or ""
        return f"AI call {model}".strip()
    if is_database_query(span):
        return f"Database query ({attributes.get('db.system.name', 'sql')})"
    if name.startswith(JOB_PREFIX):
        job = name.removeprefix(JOB_PREFIX).replace("_", " ")
        return f"Background job: {job}"
    label = STEP_LABELS.get(name, name)
    attempt = attributes.get("datalyst.attempt")
    if name == "agent generate" and attempt:
        return f"{label} (attempt {attempt})"
    return label


def duration_text(milliseconds: float) -> str:
    if milliseconds >= 1000:
        return f"{milliseconds / 1000:.1f} s"
    return f"{milliseconds:.0f} ms"
