import numpy as np


def row_alignment(heights: np.ndarray, text_height: float) -> float:
    """Higher when more texts stand at the same height, as they do in level rows."""
    steps = np.diff(np.sort(heights)) / (0.3 * text_height)
    return float(np.exp(-(steps**2)).sum())
