from collections.abc import Sequence

from datalyst.core.models import Turn

QUERY_SHOWN = 600
PREVIEW_SHOWN = 300


def render_conversation(turns: Sequence[Turn]) -> str:
    if not turns:
        return ""
    lines = ["Conversation so far (oldest first):"]
    for number, turn in enumerate(turns, start=1):
        lines += _render_turn(number, turn)
    return "\n".join(lines)


def _render_turn(number: int, turn: Turn) -> list[str]:
    kind = "Instruction" if turn.noted else "Question"
    lines = [f"{number}. {kind}: {turn.question}"]
    if turn.guidance:
        lines.append("   (Kept for how it says to answer; not a follow-up.)")
    if turn.declined:
        lines.append(f"   Not answered: {turn.declined}")
    if turn.query:
        lines.append(f"   Query: {_one_line(turn.query)}")
    if turn.row_count is not None:
        example = (
            f", for example {turn.preview[:PREVIEW_SHOWN]}" if turn.preview else ""
        )
        lines.append(f"   Result: {turn.row_count} row(s){example}")
    return lines


def _one_line(query: str) -> str:
    query = " ".join(query.split())
    return query if len(query) <= QUERY_SHOWN else f"{query[:QUERY_SHOWN]}…"
