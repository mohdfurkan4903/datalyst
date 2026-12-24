"""Spots what a user wants remembered for later chats."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from datalyst.agent.memory.limits import why_not_kept
from datalyst.core.models import Memory

# Only a message that sounds like it states something lasting is sent to the
# model for a closer look, so ordinary questions cost nothing extra.
_CUES = re.compile(
    r"\b(remember|forget|from now on|going forward|in future|in the future|always|never|"
    r"by default|default to|keep in mind|bear in mind|note that|for future|"
    r"(my|our) (fiscal|financial|reporting|working|week|quarter|year|team|region|role|"
    r"company|department|name|manager|timezone)|"
    r"i am|i'm|i work|we (use|call|define|count|measure|treat|report)|"
    r"(means|stands for|refers to|is defined as)|call (it|them|that|those)|i prefer|"
    r"don'?t (show|include|use|count))\b",
    re.IGNORECASE,
)
_REMEMBER_LINE = re.compile(
    r"^[\s\-*\d.)]*REMEMBER\s*\(\s*(all|source)\s*\)\s*:\s*(.+)$", re.IGNORECASE
)
_FORGET_LINE = re.compile(r"^[\s\-*]*FORGET\s*:\s*#?(\d+)", re.IGNORECASE)
_FORMULA = re.compile(r"[=*/]|\w_\w|[a-z][A-Z]")
_PLEASE_REMEMBER = re.compile(
    r"^\s*(please\s+)?(remember|note|keep in mind|bear in mind)( that)?[\s:,]+",
    re.IGNORECASE,
)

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

    def add(self, fact: str, *, all_sources: bool) -> None:
        if reason := why_not_kept(fact):
            if reason not in self.refused:
                self.refused.append(reason)
        elif fact and not self._has(fact):
            self.remember.append(NewMemory(fact, all_sources))

    def _has(self, fact: str) -> bool:
        return any(fact.lower() == known.text.lower() for known in self.remember)


def mentions_memory(question: str) -> bool:
    return bool(_CUES.search(question))


def render_extract_input(question: str, existing: Sequence[Memory]) -> str:
    numbered = [f"{memory.id}. {memory.text}" for memory in existing]
    known = "\n".join(numbered) or "(nothing remembered yet)"
    return f"Existing memories:\n{known}\n\nLatest message:\n{question}"


def parse_memory_update(reply: str, valid_ids: Sequence[int] = ()) -> MemoryUpdate:
    """The model's reply to ``EXTRACT_PROMPT``. Lines it wasn't asked for are left out."""
    update = MemoryUpdate()
    for line in map(str.strip, reply.splitlines()):
        if remembered := _REMEMBER_LINE.match(line):
            scope, statement = remembered.groups()
            fact = " ".join(statement.split()).strip("\"'` ")
            update.add(fact, all_sources=scope.lower() == "all")
        elif forgotten := _FORGET_LINE.match(line):
            number = int(forgotten.group(1))
            if number in valid_ids and number not in update.forget:
                update.forget.append(number)
        elif line.upper().startswith("NO_QUESTION"):
            update.only_instruction = True
    return update


def in_the_users_words(question: str, update: MemoryUpdate) -> MemoryUpdate:
    """Keep a formula as the user typed it: a model may shorten or change it."""
    said = " ".join(_PLEASE_REMEMBER.sub("", question).split())
    if (
        _is_one_new_memory(update)
        and _FORMULA.search(said)
        and why_not_kept(said) is None
    ):
        update.remember[0].text = said
    return update


def _is_one_new_memory(update: MemoryUpdate) -> bool:
    return (
        update.only_instruction
        and len(update.remember) == 1
        and not update.forget
        and not update.refused
    )
