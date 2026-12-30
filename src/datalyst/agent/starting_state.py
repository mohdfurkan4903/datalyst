from collections.abc import Sequence

from datalyst.agent.memory import render_conversation, render_memories
from datalyst.agent.state import AgentState
from datalyst.catalog.named_tables import tables_to_show, unknown_names
from datalyst.core.guidance import gives_guidance
from datalyst.core.models import DataSchema, Turn


def starting_state(
    question: str, catalog: DataSchema, turns: Sequence[Turn], memories: Sequence[str]
) -> AgentState:
    instructions = _instructions(turns)
    other_questions = [
        turn.question for turn in turns if turn.question not in instructions
    ]
    return {
        "question": question,
        "conversation": render_conversation(turns),
        "earlier_queries": [turn.query for turn in turns if turn.query],
        "memories": render_memories(memories, question),
        "instructions": "\n".join([*instructions, *memories]),
        "named": tables_to_show(
            catalog, question, instructions, memories, questions=other_questions
        ),
        "unknown": unknown_names(catalog, "\n".join([*instructions, question])),
        "catalog": catalog,
        "attempts": 0,
        "healed": False,
    }


def _instructions(turns: Sequence[Turn]) -> list[str]:
    """Earlier messages that say how to answer. The last ones count most: messages
    that said nothing else."""
    guiding_questions = [
        turn.question
        for turn in turns
        if not turn.noted and (turn.guidance or gives_guidance(turn.question))
    ]
    only_instructions = [turn.question for turn in turns if turn.noted]
    return [*guiding_questions, *only_instructions]
