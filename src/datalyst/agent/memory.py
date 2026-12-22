"""Long-term memory: spotting things a user wants remembered, and showing the
assistant what it already knows about them."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from datalyst.catalog.named import closest_first
from datalyst.core.models import Memory, Turn

MAX_FACT_LENGTH = 1000
QUERY_SHOWN = 600
PREVIEW_SHOWN = 300
MEMORIES_SHOWN_CHARS = 6000

# Only a message that sounds like it states something lasting is sent to the
# model for a closer look, so ordinary questions cost nothing extra.
CUES = re.compile(
    r"\b(remember|forget|from now on|going forward|in future|in the future|always|never|"
    r"by default|default to|keep in mind|bear in mind|note that|for future|"
    r"(my|our) (fiscal|financial|reporting|working|week|quarter|year|team|region|role|"
    r"company|department|name|manager|timezone)|"
    r"i am|i'm|i work|we (use|call|define|count|measure|treat|report)|"
    r"(means|stands for|refers to|is defined as)|call (it|them|that|those)|i prefer|"
    r"don'?t (show|include|use|count))\b",
    re.IGNORECASE,
)
# Secrets, but not columns named after them ("token_count").
_SECRET = r"(?:password|passwd|secret|api[ _-]?key|access[ _-]?key|private[ _-]?key)"
SECRETS = re.compile(
    rf"(?<!\w){_SECRET}s?(?!\w)|"
    rf"(?:{_SECRET}|token)s?\s*(?:=|:|\bis\b)|"
    r"\btokens?\s+(?=\S*\d)\S{8,}|\bbearer\b|\bcredit card\b|"
    r"\b(?:sk-|gsk_|ghp_|github_pat_|AKIA|xox[abp]-)\w{6,}|\b\d{13,19}\b",
    re.IGNORECASE,
)
_FORMULA = re.compile(r"[=*/]|\w_\w|[a-z][A-Z]")
_REMEMBER = re.compile(
    r"^\s*(please\s+)?(remember|note|keep in mind|bear in mind)( that)?[\s:,]+",
    re.IGNORECASE,
)

TOO_LONG = f"Not saved for later chats: it is longer than {MAX_FACT_LENGTH} characters."
LOOKS_SECRET = "Not saved for later chats: it looks like it holds a password or key."

EXTRACT_PROMPT = """\
You keep the long-term memory of a data-analysis assistant for one user. Read the \
user's latest message and decide what, if anything, should be remembered for \
future chats.

Remember only lasting things the user states about themselves or their data:
- a definition of a business term ("revenue means paid and shipped orders")
- a standing preference ("show amounts in EUR", "answer in short tables")
- a standing rule or filter ("ignore test customers", "our fiscal year starts in April")
- a fact about their role or focus ("I work in the EMEA sales team")
Do not remember one-off questions, anything that only applies to this one question, \
or secrets such as passwords, keys and card numbers. Write each memory as a short, \
standalone statement of at most 1000 characters. Copy formulas, conditions and \
table, column and value names exactly as the user wrote them; never shorten them.

Existing memories are numbered. If the user asks to forget or replace one, name its \
number.

Reply with lines only, from this list:
REMEMBER (all): <statement>      true for every data source
REMEMBER (source): <statement>   true only for the data source being asked about
FORGET: <number>
NO_QUESTION                      the message only gives memory instructions and \
asks nothing to be looked up in the data
NOTHING                          nothing to remember or forget"""


@dataclass
class NewMemory:
    text: str
    all_sources: bool


@dataclass
class MemoryUpdate:
    remember: list[NewMemory] = field(default_factory=list)
    forget: list[int] = field(default_factory=list)
    only_instruction: bool = False
    # Why something the user asked to remember is not kept.
    refused: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.remember and not self.forget


def mentions_memory(question: str) -> bool:
    return bool(CUES.search(question))


def render_extract_input(question: str, existing: Sequence[Memory]) -> str:
    known = (
        "\n".join(f"{m.id}. {m.text}" for m in existing)
        if existing
        else "(nothing remembered yet)"
    )
    return f"Existing memories:\n{known}\n\nLatest message:\n{question}"


_LINE = re.compile(
    r"^[\s\-*\d.)]*REMEMBER\s*\(\s*(all|source)\s*\)\s*:\s*(.+)$", re.IGNORECASE
)
_FORGET = re.compile(r"^[\s\-*]*FORGET\s*:\s*#?(\d+)", re.IGNORECASE)


def parse_memory_update(text: str, valid_ids: Sequence[int] = ()) -> MemoryUpdate:
    update = MemoryUpdate()
    for raw in text.splitlines():
        line = raw.strip()
        if remembered := _LINE.match(line):
            fact = " ".join(remembered.group(2).split()).strip("\"'` ")
            if len(fact) > MAX_FACT_LENGTH:
                _refuse(update, TOO_LONG)
            elif SECRETS.search(fact):
                _refuse(update, LOOKS_SECRET)
            elif fact and all(fact.lower() != n.text.lower() for n in update.remember):
                update.remember.append(
                    NewMemory(fact, remembered.group(1).lower() == "all")
                )
        elif forgotten := _FORGET.match(line):
            number = int(forgotten.group(1))
            if number in valid_ids and number not in update.forget:
                update.forget.append(number)
        elif line.upper().startswith("NO_QUESTION"):
            update.only_instruction = True
    return update


def _refuse(update: MemoryUpdate, reason: str) -> None:
    if reason not in update.refused:
        update.refused.append(reason)


def in_the_users_words(question: str, update: MemoryUpdate) -> MemoryUpdate:
    """Keep a formula as the user typed it: a model may shorten or change it."""
    said = " ".join(_REMEMBER.sub("", question).split())
    if (
        update.only_instruction
        and len(update.remember) == 1
        and not update.forget
        and not update.refused
        and _FORMULA.search(said)
        and len(said) <= MAX_FACT_LENGTH
        and not SECRETS.search(said)
    ):
        update.remember[0].text = said
    return update


def render_memories(memories: Sequence[str], question: str = "") -> str:
    """Saved memories, newest first. When they don't all fit, the ones closest to
    the question are kept."""
    kept: set[str] = set()
    used = 0
    for memory in closest_first(memories, question):
        if used + len(memory) <= MEMORIES_SHOWN_CHARS:
            kept.add(memory)
            used += len(memory)
    lines = [f"- {memory}" for memory in memories if memory in kept]
    if not lines:
        return ""
    return "About this user (saved from earlier chats, newest first):\n" + "\n".join(
        lines
    )


def render_conversation(turns: Sequence[Turn]) -> str:
    if not turns:
        return ""
    lines = ["Conversation so far (oldest first):"]
    for number, turn in enumerate(turns, start=1):
        kind = "Instruction" if turn.noted else "Question"
        lines.append(f"{number}. {kind}: {turn.question}")
        if turn.guidance:
            lines.append("   (Kept for how it says to answer; not a follow-up.)")
        if turn.declined:
            lines.append(f"   Not answered: {turn.declined}")
        if turn.query:
            query = " ".join(turn.query.split())
            if len(query) > QUERY_SHOWN:
                query = query[:QUERY_SHOWN] + "…"
            lines.append(f"   Query: {query}")
        if turn.row_count is not None:
            result = f"{turn.row_count} row(s)"
            if turn.preview:
                result += f", for example {turn.preview[:PREVIEW_SHOWN]}"
            lines.append(f"   Result: {result}")
    return "\n".join(lines)
