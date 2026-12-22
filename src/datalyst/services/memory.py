import logging

from datalyst.agent.memory import SECRETS, in_the_users_words, mentions_memory
from datalyst.core.exceptions import ConfigurationError, LLMError
from datalyst.core.models import Memory, MemoryOrigin
from datalyst.metastore import Metastore
from datalyst.services.analyst import AnalystService

logger = logging.getLogger(__name__)

FULL = "Memory is full. Remove something on the Memory page to save more."

HOLDS_SECRET = (
    "Not saved: this looks like it holds a password or key, and what is remembered "
    "is sent to the AI model with your questions."
)


class MemoryService:
    """Long-term memory: what the assistant keeps about each user across chats."""

    def __init__(self, metastore: Metastore) -> None:
        self._memories = metastore.memories

    def for_prompt(self, user_id: int, source_id: int) -> list[str]:
        return [m.text for m in self._memories.list(user_id, source_id)]

    def save(
        self,
        user_id: int,
        text: str,
        source_id: int | None,
        origin: MemoryOrigin,
        max_items: int,
    ) -> Memory | None:
        """Save one memory, making room by dropping the oldest learned one.
        Returns None when memory is full of things the user saved themselves."""
        if self._memories.count(user_id) >= max_items and not (
            self._memories.drop_oldest_learned(user_id)
        ):
            return None
        return self._memories.add(user_id, text, source_id, origin)

    def add(
        self, user_id: int, text: str, source_id: int | None, max_items: int
    ) -> Memory:
        """Save what a user typed in themselves."""
        _refuse_secrets(text)
        saved = self.save(user_id, text, source_id, MemoryOrigin.USER, max_items)
        if saved is None:
            raise ConfigurationError("Memory is full. Remove something to save more.")
        return saved

    def change(self, user_id: int, memory_id: int, text: str) -> Memory:
        _refuse_secrets(text)
        return self._memories.update(user_id, memory_id, text)

    def learn(
        self,
        user_id: int,
        source_id: int,
        analyst: AnalystService,
        question: str,
        max_items: int,
    ) -> tuple[list[str], bool, bool]:
        """Save what the message asks to remember. Returns what was done, whether
        the message was only an instruction with nothing to look up, and whether
        all of it was saved."""
        if not mentions_memory(question):
            return [], False, True
        existing = self._memories.list(user_id, source_id)
        try:
            update = in_the_users_words(
                question, analyst.extract_memory(question, existing)
            )
        except LLMError:
            logger.warning("Could not check a message for memories", exc_info=True)
            return [], False, True

        notes = []
        full = False
        by_id = {m.id: m for m in existing}
        for number in update.forget:
            self._memories.delete(user_id, number)
            notes.append(f"Forgot: {by_id[number].text}")
        for new in update.remember:
            scope = None if new.all_sources else source_id
            if self.save(user_id, new.text, scope, MemoryOrigin.AGENT, max_items):
                notes.append(f"Remembered: {new.text}")
            else:
                notes.append(FULL)
                full = True
                break
        notes.extend(update.refused)
        return (
            notes,
            update.only_instruction and bool(notes),
            not (full or update.refused),
        )


def _refuse_secrets(text: str) -> None:
    if SECRETS.search(text):
        raise ConfigurationError(HOLDS_SECRET)
