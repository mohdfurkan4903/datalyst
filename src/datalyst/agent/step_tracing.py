from collections.abc import Callable
from typing import Any

from datalyst import telemetry
from datalyst.agent.state import AgentState

Step = Callable[[AgentState], AgentState]


def traced(name: str, step: Step) -> Step:
    """Run a step of the agent in its own span, noting what it decided."""

    def run(state: AgentState) -> AgentState:
        with telemetry.step(f"agent {name}") as span:
            update = step(state)
            telemetry.set_attributes(span, **_attributes(name, update))
            if error := update.get("error"):
                telemetry.fail(span, error)
            return update

    return run


def _attributes(step_name: str, update: AgentState) -> dict[str, Any]:
    """An attribute without a value is left out of the span."""
    candidates = update.get("candidates")
    error_kind = update.get("error_kind")
    return {
        "datalyst.step": step_name,
        "datalyst.rewritten_question": update.get("rewritten_question"),
        "datalyst.search_terms": update.get("search_terms"),
        "datalyst.candidates": candidates.tables if candidates else None,
        "datalyst.selected": update.get("selected"),
        "datalyst.tables": update.get("tables"),
        "datalyst.attempt": update.get("attempts"),
        "datalyst.sql": update.get("query"),
        "datalyst.error_kind": str(error_kind) if error_kind else None,
        "datalyst.error": update.get("error"),
        "datalyst.healed": update.get("healed"),
        "datalyst.noted": update.get("noted"),
    }
