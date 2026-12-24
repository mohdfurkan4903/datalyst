"""Reads answers aloud with the browser's own voice.

Nothing is sent to a speech service: the browser speaks, and a voice that runs on
the computer is preferred, as answers can hold private data.
"""

import json
import re
import uuid
from datetime import date, datetime

import streamlit as st

from ui.charts import ChartSpec, choose_chart
from ui.result_data import NOT_FINITE, unique_names

ROWS_READ = 3
COLUMNS_READ = 4
WORDS_READ = 60
# A difference smaller than this share of the first value is "about the same".
STEADY = 0.02
_MIDNIGHT = re.compile(r"\d{4}-\d{2}-\d{2}(T00:00:00(\.0+)?(Z|\+00:00)?)?$")
_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")

_SPEAK = """<script>
(() => {
  const synth = window.speechSynthesis;
  if (!synth) return;
  synth.cancel();
  // One message at a time: nothing can be typed or said while an answer is read.
  // Asked of the browser again and again: it doesn't always say when it is done,
  // and the box can be drawn anew meanwhile.
  const lock = (on) => {
    for (const box of document.querySelectorAll('[data-testid="stChatInput"]')) {
      box.inert = on;
      box.style.opacity = on ? "0.5" : "";
    }
  };
  clearInterval(window.datalystReading);
  lock(false);
  const text = %s;
  if (!text) return;
  const say = () => {
    const words = new SpeechSynthesisUtterance(text);
    const voices = synth.getVoices().filter((v) => v.lang.startsWith("en"));
    const local = voices.filter((v) => v.localService);
    words.voice = local.find((v) => v.default) || local[0] || voices[0] || null;
    words.lang = words.voice ? words.voice.lang : "en-US";
    synth.speak(words);
    window.datalystReading = setInterval(() => {
      const reading = synth.speaking || synth.pending;
      lock(reading);
      if (!reading) clearInterval(window.datalystReading);
    }, 200);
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


_WATCH = """<script>
(() => {
  // The question box says nothing when it can't record: the browser's own answer
  // is the only place that tells why.
  const show = (text) => {
    document.getElementById("datalyst-mic")?.remove();
    const note = document.createElement("div");
    note.id = "datalyst-mic";
    note.setAttribute("role", "alert");
    note.textContent = text;
    note.style.cssText = "position:fixed;left:50%;bottom:7rem;z-index:1000000;" +
      "transform:translateX(-50%);max-width:min(30rem,90vw);padding:.75rem 1rem;" +
      "border-radius:.5rem;background:#7f1d1d;color:#fff;font-size:.9rem;" +
      "box-shadow:0 4px 16px rgba(0,0,0,.3)";
    document.body.append(note);
    setTimeout(() => note.remove(), 9000);
  };
  const REFUSED = "The microphone is blocked. Allow it for this site in the " +
    "browser's address bar, and for the browser in the computer's privacy settings.";
  const why = (error) => ({
    NotAllowedError: REFUSED,
    SecurityError: REFUSED,
    NotFoundError: "No microphone was found. Connect one and try again.",
    NotReadableError: "The microphone is in use by another app, or not working.",
  })[error?.name] || "The microphone could not be started.";
  // On the prototype: Safari drops what is set on navigator.mediaDevices itself.
  const devices = window.MediaDevices?.prototype;
  if (devices && !devices.datalystWatched) {
    devices.datalystWatched = true;
    const start = devices.getUserMedia;
    devices.getUserMedia = async function (wanted) {
      try {
        return await start.call(this, wanted);
      } catch (error) {
        if (wanted?.audio) show(why(error));
        throw error;
      }
    };
  }
  if (!window.datalystMicClicks) {
    window.datalystMicClicks = true;
    document.addEventListener("click", async (event) => {
      if (!event.target.closest?.('[data-testid="stChatInputMicButton"]')) return;
      if (!navigator.mediaDevices) {
        show("Browsers only record on a secure (https) address. Ask an admin.");
        return;
      }
      try {
        const state = await navigator.permissions.query({ name: "microphone" });
        if (state.state === "denied") show(REFUSED);
      } catch { /* this browser can't be asked; recording itself will tell */ }
    }, true);
  }
})();
</script>"""


def watch_microphone() -> None:
    """Say why when the browser can't record a question."""
    with st.container(key="watch-microphone", width="content"):
        st.html(_WATCH, unsafe_allow_javascript=True)


def speak(text: str) -> None:
    """Say this now, instead of whatever is being said. Empty: just stop."""
    # Values from a database end up inside a script: nothing in them may end it.
    safe = json.dumps(text).replace("<", "\\u003c").replace(">", "\\u003e")
    # As narrow as it is empty: it can be in a row of icons.
    with st.container(key=f"speak-{uuid.uuid4().hex}", width="content"):
        st.html(_SPEAK % safe, unsafe_allow_javascript=True)


def more_rows(result: dict) -> bool:
    """Whether the answer has only the first rows. Answers saved before long values
    were reported as cut say it with ``truncated``."""
    return bool(result.get("more_rows", result.get("truncated")))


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
    columns, rows = unique_names(result["columns"]), result["rows"]
    if not rows:
        return "There are no results."
    if len(rows) == 1:
        if len(columns) == 1:
            return f"{_name(columns[0])}: {_value(rows[0][0])}."
        return _short(_pairs(columns, rows[0])) + _more_columns(columns)
    spec = choose_chart(columns, rows)
    if spec.kind in ("line", "bar"):
        # What the chart shows, rather than the first rows behind it.
        described = _chart(spec, columns, rows, more_rows(result))
        if described:
            return f"{described} The chart is on the screen."
    count = f"more than {len(rows):,}" if more_rows(result) else f"{len(rows):,}"
    if len(rows) <= ROWS_READ:
        intro = f"{count} results. "
    else:
        intro = f"{count} results. The first {ROWS_READ}: "
    listed = "; ".join(
        ", ".join(_value(v) for v in row[:COLUMNS_READ]) for row in rows[:ROWS_READ]
    )
    return intro[0].upper() + _short(intro + listed)[1:] + "."


def chart_sentence(result: dict) -> str | None:
    """What a chart shows, in words, or None when a sentence can't tell it."""
    columns = unique_names(result["columns"])
    spec = choose_chart(columns, result["rows"])
    if spec.kind not in ("line", "bar"):
        return None
    return _chart(spec, columns, result["rows"], more_rows(result))


def _chart(
    spec: ChartSpec, columns: list[str], rows: list[list], truncated: bool
) -> str | None:
    """One measure over time or by category, in words. None when a chart shows more
    than a sentence can tell, or when the few rows are best read out."""
    if len(spec.y) != 1 or spec.color:
        return None
    x, y = columns.index(spec.x), columns.index(spec.y[0])
    left_out = (None, *NOT_FINITE)
    points = [(row[x], row[y]) for row in rows if row[y] not in left_out]
    if len(points) <= ROWS_READ or len({str(p[0]) for p in points}) < len(points):
        return None
    name = _name(spec.y[0])
    top = max(points, key=lambda p: p[1])
    low = min(points, key=lambda p: p[1])
    if top[1] == low[1]:
        return (
            _short(f"{name} is {_value(top[1])} for all {len(points):,} results") + "."
        )
    ends = f"The highest is {_point(spec, top)}, and the lowest is {_point(spec, low)}"
    if truncated:
        # Only part of the rows arrived: no claims about the whole.
        return _short(f"{name}, in the first {len(points):,} results. {ends}") + "."
    if spec.kind == "bar":
        return _short(f"{name} by {_name(spec.x).lower()}. {ends}") + "."
    points.sort(key=lambda p: str(p[0]))
    (start, first), (end, last) = points[0], points[-1]
    change = last - first
    if abs(change) <= abs(first) * STEADY:
        moved = f"ended about where it started, at {_value(last)}"
    else:
        went = "went up" if change > 0 else "went down"
        moved = f"{went} from {_value(first)} to {_value(last)}"
    span = f"between {_when(start)} and {_when(end)}"
    return _short(f"{name} {moved} {span}. {ends}") + "."


def _point(spec: ChartSpec, point: tuple) -> str:
    label, value = point
    shown = _when(label) if spec.kind == "line" else _value(label)
    return f"{shown}, with {_value(value)}"


_MONTH = re.compile(r"(\d{4})-?(0[1-9]|1[0-2])$")
_PART = re.compile(r"(\d{4})-([WQ])0?(\d{1,2})$")


def _when(value) -> str:
    """A point in time as people say it: "2025-03" and "202503" are March 2025."""
    text = str(value).strip()
    if month := _MONTH.match(text):
        return f"{date(int(month[1]), int(month[2]), 1):%B %Y}"
    if part := _PART.match(text):
        kind = "week" if part[2] == "W" else "quarter"
        return f"{kind} {part[3]} of {part[1]}"
    if re.fullmatch(r"\d{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return _value(text)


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
