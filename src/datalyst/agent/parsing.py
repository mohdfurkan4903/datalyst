import re
from dataclasses import dataclass

from datalyst.agent.prompts import NOTED_MARKER, REFUSAL_MARKER
from datalyst.llm.messages import message_text

# The language after the fence may be missing, with the query on the same line. A
# reply that was cut off has no closing fence.
_CODE_BLOCK = re.compile(
    r"""```
    (?>  (?! (?:SELECT|WITH|FROM) \b ) [\w-]+ [ \t]* \n
      |  (?: \w*sql | javascript | js | mongodb ) \b
    )?
    \s* (?!```) (?P<query> \S .*? ) (?: ``` | \Z )""",
    re.DOTALL | re.IGNORECASE | re.VERBOSE,
)
# Some models name the language twice.
_LANGUAGE_AGAIN = re.compile(r"\Asql[ \t]*\n\s*", re.IGNORECASE)
# Some models put the marker in a query, as they are asked for one.
_NOTED_QUERY = re.compile(
    rf"SELECT\s+'{NOTED_MARKER}'(\s+(AS\s+)?\w+)?(\s+FROM\s+dual)?", re.IGNORECASE
)
_REWRITE_FIELD = re.compile(
    r"^\W*(QUESTION|TERMS)\W*:\s*(.+)$", re.IGNORECASE | re.MULTILINE
)
_TERM_SEPARATOR = re.compile(r"[,;\n]")

__all__ = [
    "extract_query",
    "extract_refusal",
    "is_noted",
    "message_text",
    "parse_rewrite",
]


def extract_query(text: str) -> str:
    match = _CODE_BLOCK.search(text)
    query = (match["query"] if match else text.replace("```", "")).strip()
    return _LANGUAGE_AGAIN.sub("", query)


def extract_refusal(text: str) -> str | None:
    for candidate in (text, extract_query(text)):
        if candidate.startswith(REFUSAL_MARKER):
            reason = candidate.removeprefix(REFUSAL_MARKER).strip()
            return reason or "the question cannot be answered"
    return None


def is_noted(text: str) -> bool:
    """The message was only an instruction for later questions."""
    reply = extract_query(text).strip(" .:;`*\n")
    return reply == NOTED_MARKER or bool(_NOTED_QUERY.fullmatch(reply))


@dataclass(frozen=True)
class Rewrite:
    question: str | None
    terms: list[str]


def parse_rewrite(text: str) -> Rewrite:
    fields = {
        label.upper(): value.strip() for label, value in _REWRITE_FIELD.findall(text)
    }
    terms = [term.strip() for term in _TERM_SEPARATOR.split(fields.get("TERMS", ""))]
    return Rewrite(
        question=fields.get("QUESTION") or None,
        terms=[term for term in terms if term],
    )
