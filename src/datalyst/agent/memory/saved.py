from collections.abc import Sequence

from datalyst.catalog.named_tables import closest_first

MEMORIES_SHOWN_CHARS = 6000


def render_memories(memories: Sequence[str], question: str = "") -> str:
    """Saved memories, newest first. When they don't all fit, the ones closest to
    the question are kept."""
    kept = _closest_that_fit(memories, question)
    lines = [f"- {memory}" for memory in memories if memory in kept]
    if not lines:
        return ""
    heading = "About this user (saved from earlier chats, newest first):"
    return "\n".join([heading, *lines])


def _closest_that_fit(memories: Sequence[str], question: str) -> set[str]:
    kept: set[str] = set()
    room = MEMORIES_SHOWN_CHARS
    for memory in closest_first(memories, question):
        if len(memory) <= room:
            kept.add(memory)
            room -= len(memory)
    return kept
