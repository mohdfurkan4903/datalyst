import plotly.graph_objects as go
import streamlit as st

from ui.traces.steps import Step

# In the order of the legend.
KIND_COLORS = {
    "Operation": "#7d858f",
    "Step": "#257de0",
    "AI call": "#f47230",
    "Database query": "#00b894",
    "Error": "#dc3c3d",
}
SHORTEST_BAR_MS = 0.5  # a shorter one could not be seen
ROW_HEIGHT = 26
GREATEST_HEIGHT = 900
INDENT = "  "


def show_timeline(steps: list[Step], key: str) -> None:
    # Plotly puts bars with the same name in one row, so each name has its number.
    row_names = [f"{_row_text(step)} ·{index}" for index, step in enumerate(steps)]
    figure = go.Figure()
    for kind, color in KIND_COLORS.items():
        rows = [
            (row_name, step)
            for row_name, step in zip(row_names, steps, strict=True)
            if step.kind == kind
        ]
        if rows:
            figure.add_trace(_bars(kind, color, rows))
    figure.update_yaxes(
        categoryorder="array",
        categoryarray=list(reversed(row_names)),
        tickmode="array",
        tickvals=row_names,
        ticktext=[_row_text(step) for step in steps],
    )
    figure.update_xaxes(title="milliseconds from the start", side="bottom")
    figure.update_layout(
        barmode="overlay",
        height=min(80 + ROW_HEIGHT * len(steps), GREATEST_HEIGHT),
        margin={"l": 10, "r": 10, "t": 40, "b": 10},
        # Above: below, it would lie on the title of the axis.
        legend={"orientation": "h", "y": 1, "yanchor": "bottom"},
    )
    st.plotly_chart(figure, width="stretch", key=f"timeline-{key}")


def _row_text(step: Step) -> str:
    return INDENT * step.depth + step.label


def _bars(kind: str, color: str, rows: list[tuple[str, Step]]) -> go.Bar:
    return go.Bar(
        name=kind,
        orientation="h",
        y=[row_name for row_name, _ in rows],
        x=[max(step.span["duration_ms"], SHORTEST_BAR_MS) for _, step in rows],
        base=[step.offset_ms for _, step in rows],
        marker_color=color,
        hovertemplate="%{y}<br>starts at %{base:.0f} ms, takes %{x:.0f} ms"
        "<extra></extra>",
    )
