from datalyst.config.option_definition import Option
from datalyst.config.settings import SPEAKERS

LLM_PROVIDERS = (
    "openai",
    "anthropic",
    "google_genai",
    "groq",
    "ollama",
    "lmstudio",
    "vllm",
)
VOICE_PROVIDERS = ("openai", "groq", "local")
EMBEDDING_PROVIDERS = ("openai", "google_genai", "ollama")

LLM = (
    Option("llm", "provider", "LLM provider.", LLM_PROVIDERS),
    Option(
        "llm", "model", "Model name, for example gpt-4.1-mini or claude-sonnet-5-6."
    ),
    Option("llm", "api_key", "API key for the provider. Not needed for local servers."),
    Option(
        "llm", "base_url", "Custom endpoint, for an OpenAI-compatible or local server."
    ),
    Option(
        "llm", "temperature", "Sampling temperature; 0 gives the most consistent SQL."
    ),
    Option("llm", "timeout_seconds", "Time limit for one model call."),
    Option("llm", "max_retries", "Retries for a failed model call."),
)

DESCRIBE = (
    Option(
        "describe", "enabled", "Write descriptions of tables and columns with the LLM."
    ),
    Option(
        "describe",
        "sample_rows",
        "Sample rows per table sent with a description request, for sources whose data policy allows rows.",
    ),
    Option(
        "describe",
        "provider",
        "A separate, cheaper provider for descriptions. Empty uses the question model.",
        LLM_PROVIDERS,
    ),
    Option(
        "describe", "model", "Model for descriptions. Empty uses the question model."
    ),
    Option("describe", "api_key", "API key for the description provider."),
    Option("describe", "base_url", "Custom endpoint for the description provider."),
)

EMBEDDINGS = (
    Option(
        "embeddings",
        "provider",
        "Embedding provider. Empty turns meaning-based search off; keyword search still works.",
        EMBEDDING_PROVIDERS,
    ),
    Option(
        "embeddings", "model", "Embedding model, for example text-embedding-3-small."
    ),
    Option(
        "embeddings",
        "api_key",
        "API key for embeddings. Empty reuses the LLM key when the provider is the same.",
    ),
    Option("embeddings", "base_url", "Custom endpoint for embeddings."),
    Option(
        "embeddings",
        "columns",
        "Embed every column as well as every table (better recall, more vectors).",
    ),
)

VOICE = (
    Option(
        "voice",
        "enabled",
        "Let people speak their questions. Needs a provider that turns speech into text; recordings are sent to it and not kept by Datalyst.",
    ),
    Option(
        "voice",
        "provider",
        "Speech-to-text provider. Empty uses the question model's provider when it is openai or groq. 'local' is any OpenAI-compatible server at the base URL.",
        VOICE_PROVIDERS,
    ),
    Option(
        "voice",
        "model",
        "Speech-to-text model. Empty uses gpt-transcribe on OpenAI and whisper-large-v3-turbo on Groq.",
    ),
    Option(
        "voice",
        "api_key",
        "API key for speech-to-text. Empty reuses the LLM key when the provider is the same.",
    ),
    Option("voice", "base_url", "Custom endpoint for speech-to-text."),
    Option(
        "voice",
        "language",
        "Two-letter code of the language people speak, such as en or hi. Empty detects it.",
    ),
)

READING = (
    Option(
        "reading",
        "enabled",
        "Read answers aloud with a natural voice that runs beside Datalyst, so the text stays on your server. Off, or when it can't be reached, the browser's own voice reads them.",
    ),
    Option(
        "reading",
        "url",
        "Address of the natural voice, a Pocket TTS server. Docker sets it. Empty uses the browser's own voice.",
    ),
    Option("reading", "speaker", "Whose voice reads the answers.", SPEAKERS),
)
