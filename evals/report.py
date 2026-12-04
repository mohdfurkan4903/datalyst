"""Summarize a results file (one JSON line per case) as Markdown."""

import json
from collections import Counter, defaultdict
from pathlib import Path

CATEGORY_HELP = {
    "correct": "same rows as the reference",
    "presentation": "right answer, but extra or reordered columns",
    "retrieval_miss": "the model was never shown a table the answer needs",
    "wrong_result": "ran, but returned different rows",
    "sql_error": "no valid SQL after all repair attempts",
    "declined": "the analyst refused the question",
    "eval_error": "the harness could not score it",
}


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "-"


def _table(rows: dict[str, list[dict]]) -> list[str]:
    lines = ["| | cases | exact | lenient |", "|---|---:|---:|---:|"]
    for key in sorted(rows):
        group = rows[key]
        exact = sum(r["exact"] for r in group)
        lenient = sum(r["lenient"] for r in group)
        lines.append(
            f"| {key or '-'} | {len(group)} | {_pct(exact, len(group))} "
            f"| {_pct(lenient, len(group))} |"
        )
    return lines


def render(results: list[dict], title: str) -> str:
    total = len(results)
    exact = sum(r["exact"] for r in results)
    lenient = sum(r["lenient"] for r in results)
    seconds = sum(r["duration_ms"] for r in results) / 1000
    lines = [
        f"# {title}",
        "",
        (
            f"**Execution accuracy: {_pct(exact, total)}** ({exact}/{total}); "
            f"lenient {_pct(lenient, total)}. "
            f"Average {seconds / max(total, 1):.1f}s per question, "
            f"{sum(r['attempts'] for r in results) / max(total, 1):.2f} attempts."
        ),
        "",
        "## By difficulty",
        "",
    ]
    by_difficulty: dict[str, list[dict]] = defaultdict(list)
    by_db: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_difficulty[r["difficulty"]].append(r)
        by_db[r["db"]].append(r)
    lines += _table(by_difficulty)
    lines += ["", "## By database", ""]
    lines += _table(by_db)

    counts = Counter(r["category"] for r in results)
    lines += ["", "## Outcomes", "", "| outcome | cases | meaning |", "|---|---:|---|"]
    for category, count in counts.most_common():
        lines.append(f"| {category} | {count} | {CATEGORY_HELP.get(category, '')} |")

    failures = [r for r in results if not r["exact"]]
    if failures:
        lines += ["", "## Failures", ""]
        for r in sorted(failures, key=lambda r: (r["category"], r["id"])):
            lines += [
                f"### {r['id']} ({r['db']}, {r['difficulty'] or '-'}): {r['category']}",
                "",
                r["question"].replace("\n", "  \n"),
                "",
                "Reference:",
                "```sql",
                r["gold_sql"].strip(),
                "```",
            ]
            if r["predicted_sql"]:
                lines += ["Predicted:", "```sql", r["predicted_sql"].strip(), "```"]
            if r["agent_error"] or r["eval_error"]:
                lines.append(f"Error: {r['agent_error'] or r['eval_error']}")
            if r["category"] == "retrieval_miss":
                lines.append(
                    f"Needed {', '.join(r['gold_tables'])}; shown "
                    f"{', '.join(r['seen_tables']) or 'nothing'}."
                )
            lines.append(
                f"Rows: reference {r['gold_rows']}, predicted {r['predicted_rows']}."
            )
            lines.append("")
    return "\n".join(lines) + "\n"


def write_report(path: Path, title: str | None = None) -> Path:
    target = path.with_suffix(".md")
    target.write_text(render(load(path), title or path.stem))
    return target
