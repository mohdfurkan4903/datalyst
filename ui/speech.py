"""Reads answers aloud with the browser's own voice.

Nothing is sent to a speech service: the browser speaks, and a voice that runs on
the computer is preferred, as answers can hold private data.
"""

import json
import re
import uuid
from datetime import date, datetime

import streamlit as st

ROWS_READ = 3
COLUMNS_READ = 4
WORDS_READ = 60
_MIDNIGHT = re.compile(r"\d{4}-\d{2}-\d{2}(T00:00:00(\.0+)?(Z|\+00:00)?)?$")
_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")

_SPEAK = """<script>
(() => {
  const synth = window.speechSynthesis;
  if (!synth) return;
  synth.cancel();
  const text = %s;
  if (!text) return;
  const say = () => {
    const words = new SpeechSynthesisUtterance(text);
    const voices = synth.getVoices().filter((v) => v.lang.startsWith("en"));
    const local = voices.filter((v) => v.localService);
    words.voice = local.find((v) => v.default) || local[0] || voices[0] || null;
    words.lang = words.voice ? words.voice.lang : "en-US";
    synth.speak(words);
  };
  // Chrome loads its voices only after the first time they are asked for.
  if (synth.getVoices().length) say();
  else {
    let said = false;
    const once = () => { if (!said) { said = true; say(); } };
    synth.addEventListener("voiceschanged", once, { once: true });
    setTimeout(once, 700);
  }
})();
</script>"""


def speak(text: str) -> None:
    """Say this now, instead of whatever is being said. Empty: just stop."""
    # Values from a database end up inside a script: nothing in them may end it.
    safe = json.dumps(text).replace("<", "\\u003c").replace(">", "\\u003e")
    with st.container(key=f"speak-{uuid.uuid4().hex}"):
        st.html(_SPEAK % safe, unsafe_allow_javascript=True)


def spoken_answer(answer: dict) -> str:
    """An answer in a sentence or two. The rest is on screen."""
    if answer.get("noted"):
        return "Got it. I'll follow this for the rest of this chat."
    if error := answer.get("error"):
        if error.startswith("Declined"):
            return _short(error.removeprefix("Declined").lstrip(": "))
        return "Sorry, I couldn't answer that. The details are on the screen."
    result = answer.get("result")
    if not result:
        notes = answer.get("memory_notes") or []
        return _short(". ".join(notes))
    columns, rows = result["columns"], result["rows"]
    if not rows:
        return "There are no results."
    if len(rows) == 1:
        if len(columns) == 1:
            return f"{_name(columns[0])}: {_value(rows[0][0])}."
        return _short(_pairs(columns, rows[0])) + _more_columns(columns)
    count = f"more than {len(rows):,}" if result.get("truncated") else f"{len(rows):,}"
    if len(rows) <= ROWS_READ:
        intro = f"{count} results. "
    else:
        intro = f"{count} results. The first {ROWS_READ}: "
    listed = "; ".join(
        ", ".join(_value(v) for v in row[:COLUMNS_READ]) for row in rows[:ROWS_READ]
    )
    return intro[0].upper() + _short(intro + listed)[1:] + "."


def _pairs(columns: list[str], row: list) -> str:
    shown = zip(columns[:COLUMNS_READ], row, strict=False)
    return ", ".join(f"{_name(c)}: {_value(v)}" for c, v in shown) + "."


def _more_columns(columns: list[str]) -> str:
    return " The rest is on the screen." if len(columns) > COLUMNS_READ else ""


def _name(column: str) -> str:
    return re.sub(r"[_\W]+", " ", column).strip().lower().capitalize() or "Result"


def _value(value) -> str:
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return str(value) if 1900 <= value <= 2100 else f"{value:,}"
    if isinstance(value, list | dict):
        return f"{len(value)} items"
    text = str(value).strip()
    try:
        if _MIDNIGHT.match(text):
            return _day(date.fromisoformat(text[:10]))
        if _MOMENT.match(text):
            moment = datetime.fromisoformat(text)
            return f"{_day(moment)} at {moment:%H:%M}"
        if re.fullmatch(r"-?\d+\.\d+", text):  # exact decimals arrive as text
            return _value(float(text))
    except ValueError:
        pass
    return text or "nothing"


def _day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _short(text: str) -> str:
    words = text.split()
    if len(words) <= WORDS_READ:
        return " ".join(words)
    return " ".join(words[:WORDS_READ]) + ", and more on the screen"
