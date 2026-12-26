PROVIDERS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google_genai": "Google Gemini",
    "groq": "Groq",
    "ollama": "Ollama (your own server)",
    "lmstudio": "LM Studio (your own server)",
    "vllm": "vLLM or another OpenAI-compatible server",
    "local": "Your own OpenAI-compatible server",
}
# With how high each one speaks.
SPEAKERS = {
    "alba": "Alba: medium",
    "marius": "Marius: medium",
    "javert": "Javert: very deep, slow",
    "mary": "Mary: high",
    "michael": "Michael: deep",
    "jane": "Jane: high",
}
NO_PROVIDER = {
    "embeddings": "Off",
    "describe": "Same as the main model",
    "voice": "Same as the main model",
}
KEYLESS_PROVIDERS = {"ollama", "lmstudio", "vllm"}
OWN_SERVERS = KEYLESS_PROVIDERS | {"local"}


def provider_name(provider: str) -> str:
    return PROVIDERS.get(provider, provider)


def choice_name(choice: str) -> str:
    return SPEAKERS.get(choice) or provider_name(choice)


def model_ready(options: list[dict]) -> bool:
    """Whether the main model has what it needs: a key, or a server of your own."""
    by_name = {option["name"]: option for option in options}
    provider = by_name.get("llm.provider") or {}
    key = by_name.get("llm.api_key") or {}
    return bool(key.get("is_set")) or provider.get("value") in KEYLESS_PROVIDERS
