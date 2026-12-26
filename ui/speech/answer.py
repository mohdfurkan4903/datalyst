from typing import Any

from ui.charts import Views, choose_chart, choose_views
from ui.result_data import more_rows, unique_names
from ui.speech.chart import describe_chart
from ui.speech.words import say_name, say_value, shorten

ROWS_READ = 3
COLUMNS_READ = 4

NOTHING_FOUND = "Nothing matched your question."
NOTED = "Got it. I'll follow this for the rest of this chat."


def spoken_answer(answer: dict) -> str:
    """An answer in a sentence or two. The rest is on screen."""
    if answer.get("noted"):
        return NOTED
    if error := answer.get("error"):
        return _say_failure(error)
    if text := answer.get("text"):
        return shorten(text)
    if result := answer.get("result"):
        views = choose_views(
            result, answer.get("question") or "", answer.get("query") or ""
        )
        return _say_result(result, views)
    return shorten(". ".join(answer.get("memory_notes") or []))


def _say_failure(error: str) -> str:
    if error.startswith("Declined"):
        return shorten(error.removeprefix("Declined").lstrip(": "))
    return "Sorry, I couldn't answer that. The details are on the screen."


def _say_result(result: dict, views: Views) -> str:
    columns, rows = unique_names(result["columns"]), result["rows"]
    if not rows:
        return NOTHING_FOUND
    if len(rows) == 1:
        return _say_only_row(columns, rows[0])
    # What the chart shows, rather than the first rows behind it.
    chart = choose_chart(columns, rows)
    if described := describe_chart(chart, columns, rows, more_rows(result)):
        where = "chart" if views.shows_chart else "table"
        return f"{described} The {where} is on the screen."
    return _say_first_rows(rows, more_rows(result))


def _say_only_row(columns: list[str], row: list[Any]) -> str:
    if len(columns) == 1:
        return f"{say_name(columns[0])}: {say_value(row[0])}."
    pairs = zip(columns[:COLUMNS_READ], row, strict=False)
    said = ", ".join(f"{say_name(name)}: {say_value(value)}" for name, value in pairs)
    rest = " The rest is on the screen." if len(columns) > COLUMNS_READ else ""
    return shorten(f"{said}.") + rest


def _say_first_rows(rows: list[list[Any]], has_more: bool) -> str:
    count = f"More than {len(rows):,}" if has_more else f"{len(rows):,}"
    which = f" The first {ROWS_READ}:" if len(rows) > ROWS_READ else ""
    first = [", ".join(map(say_value, row[:COLUMNS_READ])) for row in rows[:ROWS_READ]]
    return shorten(f"{count} results.{which} {'; '.join(first)}") + "."
