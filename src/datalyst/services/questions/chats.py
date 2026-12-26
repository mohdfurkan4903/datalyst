from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import Conversation
from datalyst.metastore import Metastore


class Chats:
    """A person's chats. One of somebody else looks as if it didn't exist."""

    def __init__(self, metastore: Metastore) -> None:
        self._conversations = metastore.conversations

    def own(self, user_id: int, conversation_id: int) -> Conversation:
        chat = self._conversations.get(conversation_id)
        if chat.user_id != user_id:
            raise _missing(conversation_id)
        return chat

    def continue_or_start(
        self, user_id: int, source_id: int, question: str, conversation_id: int | None
    ) -> int:
        """The id of the chat this question belongs to."""
        if conversation_id is None:
            return self._conversations.create(user_id, source_id, question).id
        chat = self.own(user_id, conversation_id)
        if chat.source_id != source_id:
            raise NotFoundError(
                f"Chat {conversation_id} is about another data source. Leave out the "
                "source to go on with it, or the chat to start a new one."
            )
        return chat.id


def _missing(conversation_id: int) -> NotFoundError:
    return NotFoundError(f"Chat {conversation_id} does not exist.")
