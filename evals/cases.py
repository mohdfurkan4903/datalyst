"""Eval cases: a question about one database, with the reference SQL."""

import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class EvalCase:
    id: str
    db: str
    question: str
    sql: str
    evidence: str = ""
    difficulty: str = ""

    def prompt(self, with_evidence: bool) -> str:
        """The question as the analyst sees it. BIRD's evidence is a hint written
        by the annotator (e.g. "eligible free rate = Free Meal Count / Enrollment");
        the standard BIRD setting includes it."""
        if with_evidence and self.evidence.strip():
            return f"{self.question.strip()}\nHint: {self.evidence.strip()}"
        return self.question.strip()


def load_bird(path: Path) -> list[EvalCase]:
    """BIRD mini-dev JSON: a list of {question_id, db_id, question, evidence,
    SQL, difficulty}."""
    items = json.loads(path.read_text())
    return [
        EvalCase(
            id=f"bird-{item.get('question_id', number)}",
            db=item["db_id"],
            question=item["question"],
            sql=item["SQL"],
            evidence=item.get("evidence") or "",
            difficulty=item.get("difficulty") or "",
        )
        for number, item in enumerate(items)
    ]


def load_yaml(path: Path) -> list[EvalCase]:
    """Our own sets: ``db`` at the top, then ``cases`` with id, question, sql and
    optional difficulty."""
    data = yaml.safe_load(path.read_text())
    return [
        EvalCase(
            id=str(item["id"]),
            db=data["db"],
            question=item["question"],
            sql=item["sql"],
            evidence=item.get("evidence", ""),
            difficulty=item.get("difficulty", ""),
        )
        for item in data["cases"]
    ]


def load_terms(path: Path) -> dict[str, str]:
    """The business terms of one of our own sets: ``terms`` at the top."""
    return yaml.safe_load(path.read_text()).get("terms", {})
