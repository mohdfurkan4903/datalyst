"""Reads scanned pages on this computer. No page leaves it."""

import importlib.util
import os
from collections.abc import Sequence
from itertools import pairwise
from statistics import median
from typing import Any

from datalyst.pdf.layout import Sheet, add_drawn, level_rules

# Below this the page is probably the wrong way round, or not in Latin letters
# or Chinese.
READABLE = 0.85
SURE = 0.8  # below this a word is shown to the person as hard to read
THREADS = 4


def installed() -> bool:
    return all(importlib.util.find_spec(m) for m in ("rapidocr", "onnxruntime"))


class Reader:
    def __init__(self) -> None:
        import onnxruntime
        from rapidocr import RapidOCR

        # It can report its use to its makers. Nothing about a page leaves here.
        onnxruntime.disable_telemetry_events()
        threads = min(THREADS, os.cpu_count() or 1)
        self._engine = RapidOCR(
            params={
                "Global.log_level": "critical",
                "Global.use_cls": False,
                "EngineConfig.onnxruntime.intra_op_num_threads": threads,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            }
        )

    def sheet(self, picture, number: int, scale: float) -> tuple[Sheet, int, float]:
        """What is on the picture of a page, how far it was turned clockwise to be
        upright, and how well it could be read, from 0 to 1."""
        import numpy as np

        image = np.asarray(picture.convert("RGB"))
        found, turn = self._upright(image)
        image = np.rot90(image, -turn // 90)
        height, width = image.shape[:2]
        if not found:
            # The back of a sheet: nothing was missed.
            blank = float((image.min(axis=2) < 128).mean()) < 0.003
            empty = Sheet(number, width / scale, height / scale, [])
            return empty, turn, 1.0 if blank else 0.0
        level = _Level(found, image)
        words = [
            {**w, "piece": i}
            for i, piece in enumerate(found)
            for w in _words(piece, level, scale)
        ]
        sheet = Sheet(number, width / scale, height / scale, words)
        _add_lines(sheet, image, level, scale)
        return sheet, turn, _score(found)

    def _upright(self, image) -> tuple[list[dict], int]:
        import numpy as np

        found = self._read(image)
        sideways = sum(1 for f in found if _tall(f["box"])) > 0.5 * len(found)
        if found and not sideways and _score(found) >= READABLE:
            return found, 0
        # Letters on their side or upside down are read, but as nonsense.
        best, turned = found, 0
        for turn in (90, 270) if sideways else (180,):
            other = self._read(np.ascontiguousarray(np.rot90(image, -turn // 90)))
            if _score(other) > _score(best) + 0.02 or (sideways and turned == 0):
                best, turned = other, turn
            if _score(best) >= 0.95:
                break
        return best, turned

    def _read(self, image) -> list[dict]:
        result = self._engine(image, use_cls=False, return_word_box=True)
        if result.boxes is None:
            return []
        words = result.word_results or [()] * len(result.txts)
        return [
            {"box": box, "text": text, "score": float(score), "words": pieces}
            for box, text, score, pieces in zip(
                result.boxes, result.txts, result.scores, words, strict=True
            )
            if text.strip()
        ]


def _score(found: list[dict]) -> float:
    """How sure the reading is, by the length of the texts."""
    letters = sum(len(f["text"]) for f in found)
    return sum(f["score"] * len(f["text"]) for f in found) / letters if letters else 0


def _tall(box) -> bool:
    across = abs(box[1][0] - box[0][0]) + abs(box[1][1] - box[0][1])
    down = abs(box[3][0] - box[0][0]) + abs(box[3][1] - box[0][1])
    return down > 1.2 * across


class _Level:
    """Puts what lies on a tilted line of a photo or a scan back on a level one."""

    def __init__(self, found: list[dict], image) -> None:
        height, width = image.shape[:2]
        self.x, self.y = width / 2, height / 2
        strips = _strips(found, image)
        self.slope = _tilt(strips, width, range(-160, 161))
        self.change = 0.0
        # A photo taken at an angle tilts more at one end of the page.
        half = strips.shape[1] // 2
        near = range(round(self.slope * 2000) - 24, round(self.slope * 2000) + 25)
        if min(strips[:, :half].sum(), strips[:, half:].sum()) > 0.25 * strips.sum():
            top = _tilt(strips[:, :half], width, near)
            bottom = _tilt(strips[:, half:], width, near)
            self.change = (bottom - top) / self.y
            self.slope = (top + bottom) / 2
        self._align(found)

    def _align(self, found: list[dict]) -> None:
        """Turns the page a little further until the texts of a row, which can be
        far apart, are on one line."""
        import numpy as np

        corners = np.array([f["box"] for f in found], dtype=float)
        centres = corners.mean(axis=1)
        tall = float(np.median(np.abs(corners[:, 3, 1] - corners[:, 0, 1])))
        if len(found) < 8 or tall <= 0:
            return
        across, down = centres[:, 0] - self.x, centres[:, 1] - self.y
        best = (-1.0, 0.0, 0.0)
        ends = np.linspace(-0.004, 0.004, 9)
        for more in np.linspace(-0.004, 0.004, 17):
            for bend in ends:
                change = self.change + bend / self.y
                level = np.sort(down - (self.slope + more + change * down) * across)
                gaps = np.diff(level) / (0.3 * tall)
                # Small steps between neighbours: many texts on one line. Only a
                # clear gain is worth turning the page any further.
                score = float(np.exp(-(gaps**2)).sum())
                score *= 1 - 12 * abs(more) - 12 * abs(bend)
                if score > best[0]:
                    best = (score, float(more), float(bend / self.y))
        self.slope += best[1]
        self.change += best[2]

    def point(self, x: float, y: float) -> tuple[float, float]:
        slope = self.slope + self.change * (y - self.y)
        return x + self.slope * (y - self.y), y - slope * (x - self.x)


def _strips(found: list[dict], image):
    """How dark each line of dots is, in 48 strips from left to right. Only the
    texts count: the shadow at the edge of the paper is level."""
    import cv2
    import numpy as np

    grey = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2GRAY)
    dark = cv2.adaptiveThreshold(
        grey, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 35, 15
    )
    texts = np.zeros_like(dark)
    for piece in found:
        cv2.fillPoly(texts, [np.asarray(piece["box"], dtype=np.int32)], 1)
    parts = np.array_split(dark * texts, 48, axis=1)
    return np.stack([part.sum(axis=1, dtype=np.float32) for part in parts])


def _tilt(strips, width: int, steps: range) -> float:
    """The tilt, in 1/2000, at which the lines of text are parted most clearly."""
    import numpy as np

    count = len(strips)
    places = (np.arange(count) + 0.5) / count * width - width / 2
    best, tilt = -1.0, 0.0
    for step in steps:
        slope = step / 2000
        level = sum(
            np.roll(strip, -round(slope * x))
            for strip, x in zip(strips, places, strict=True)
        )
        score = float((np.diff(level) ** 2).sum())
        if score > best:
            best, tilt = score, slope
    return tilt


def _words(piece: dict, level: _Level, scale: float) -> list[dict]:
    parts = [(w[0], float(w[1]), w[2]) for w in piece["words"] if w[0].strip()]
    if not parts:
        parts = [(piece["text"], piece["score"], piece["box"])]
    words: list[dict] = []
    for text, score, box in parts:
        corners = [level.point(float(x), float(y)) for x, y in box]
        x0 = (corners[0][0] + corners[3][0]) / 2 / scale
        x1 = (corners[1][0] + corners[2][0]) / 2 / scale
        top = (corners[0][1] + corners[1][1]) / 2 / scale
        bottom = (corners[2][1] + corners[3][1]) / 2 / scale
        # The boxes leave space around the letters.
        space = 0.15 * (bottom - top)
        top, bottom = top + space, bottom - space
        before = words[-1] if words else None
        # Chinese has no spaces: its letters come one by one.
        if (
            before
            and x0 - before["x1"] < 0.12 * (bottom - top)
            and (f"{before['text']}{text}" in piece["text"])
        ):
            before.update(text=before["text"] + text, x1=x1)
            before["score"] = min(before["score"], score)
            continue
        words.append(
            {
                "text": text,
                "x0": x0,
                "x1": max(x1, x0 + 0.1),
                "top": top,
                "bottom": max(bottom, top + 0.1),
                "score": score,
            }
        )
    return words


# --- Lines -------------------------------------------------------------------


def _add_lines(sheet: Sheet, image, level: _Level, scale: float) -> None:
    """The tables whose lines can be seen."""
    from pdfplumber.table import (
        Table,
        cells_to_tables,
        edges_to_intersections,
        intersections_to_cells,
        merge_edges,
    )

    edges = [
        edge
        for edge in _edges(image, level, scale)
        if not any(_strikes(edge, word) for word in sheet.words)
    ]
    edges = _mended(edges, sheet.words)
    sheet.rules = level_rules(edges)
    edges = merge_edges(edges, 5, 5, 6, 6)
    cells = intersections_to_cells(edges_to_intersections(edges, 6, 6))
    for boxes in cells_to_tables(cells) if cells else []:
        table = Table(None, boxes)
        if _cut_short(table.bbox, sheet.words):
            continue  # some of its lines are too faint: the texts say more
        add_drawn(sheet, table, _texts(table, sheet.words))


GAP = 8  # points: thin lines come through a scan in pieces


def _mended(edges: list[dict], words: Sequence[dict]) -> list[dict]:
    """Joins the pieces of the lines, and leaves out what only looks like one."""
    upright = []
    for row in _rows([e for e in edges if e["orientation"] == "v"], "x0"):
        row.sort(key=lambda e: e["top"])
        upright.append(row[0])
        for piece in row[1:]:
            # A wider gap can be a merged cell.
            if piece["top"] - upright[-1]["bottom"] < GAP:
                bottom = max(upright[-1]["bottom"], piece["bottom"])
                upright[-1] = _edge(
                    upright[-1]["x0"], upright[-1]["top"], bottom=bottom
                )
            else:
                upright.append(piece)
    level = []
    for row in _rows([e for e in edges if e["orientation"] == "h"], "top"):
        level += _over_columns(row, upright, words)
    return [*level, *upright]


def _edge(x0: float, top: float, x1: float = 0, bottom: float = 0) -> dict[str, Any]:
    """A line across the page if ``x1`` is given, or else one down to ``bottom``."""
    across = bool(x1)
    x1, bottom = (x1, top) if across else (x0, bottom)
    return {
        "x0": x0,
        "x1": x1,
        "top": top,
        "bottom": bottom,
        "width": x1 - x0,
        "height": bottom - top,
        "orientation": "h" if across else "v",
    }


def _rows(edges: list[dict], at: str) -> list[list[dict]]:
    """The edges that are pieces of one line."""
    rows: list[list[dict]] = []
    for edge in sorted(edges, key=lambda e: e[at]):
        if rows and edge[at] - rows[-1][-1][at] < 1.5:
            rows[-1].append(edge)
        else:
            rows.append([edge])
    return rows


def _over_columns(
    pieces: list[dict], upright: list[dict], words: Sequence[dict]
) -> list[dict]:
    """A line in a table goes over whole columns. What is under one value is the
    lower side of its digits."""
    top = median(p["top"] for p in pieces)
    x0 = min(p["x0"] for p in pieces) - 3 * GAP
    x1 = max(p["x1"] for p in pieces) + 3 * GAP
    borders = sorted(
        e["x0"]
        for e in upright
        if e["bottom"] - e["top"] > 3 * GAP
        and e["top"] - GAP < top < e["bottom"] + GAP
        and x0 < e["x0"] < x1
    )
    if len(borders) < 3:
        return pieces
    columns = list(pairwise(borders))
    shares = [
        sum(max(0, min(b, p["x1"]) - max(a, p["x0"])) for p in pieces) / max(1.0, b - a)
        for a, b in columns
    ]
    sure = sum(share > 0.6 for share in shares)
    if sure < 2 and sure < len(columns) / 2:
        return []
    kept = [
        column
        for column, share in zip(columns, shares, strict=True)
        if share > 0.6
        or 2 * sure >= len(columns)
        and (share > 0.2 or _between_values(top, column, words))
    ]
    outside = [p for p in pieces if p["x1"] < borders[0] or p["x0"] > borders[-1]]
    return [*(_edge(a, top, x1=b) for a, b in kept), *outside]


def _between_values(
    top: float, column: tuple[float, float], words: Sequence[dict]
) -> bool:
    """Whether values touch the line from both sides: they hide it on a scan. In
    a merged cell the text would be on the line, or on one side of it."""
    inside = [w for w in words if column[0] < (w["x0"] + w["x1"]) / 2 < column[1]]
    above = any(abs(w["bottom"] - top) < 4 for w in inside)
    return above and any(abs(w["top"] - top) < 4 for w in inside)


def _strikes(edge: dict, word: dict) -> bool:
    """Whether the "line" runs through a word: then it is made of its letters."""
    tall, wide = word["bottom"] - word["top"], word["x1"] - word["x0"]
    if edge["orientation"] == "h":
        inside = word["top"] + 0.1 * tall < edge["top"] < word["bottom"] - 0.1 * tall
        shared = min(edge["x1"], word["x1"]) - max(edge["x0"], word["x0"])
        return inside and shared > 0.5 * wide
    inside = word["x0"] + 1 < edge["x0"] < word["x1"] - 1
    shared = min(edge["bottom"], word["bottom"]) - max(edge["top"], word["top"])
    return inside and shared > 0.5 * tall


def _cut_short(box, words: Sequence[dict]) -> bool:
    """Whether the rows go on beside the lines that were seen."""
    rows = [w for w in words if box[1] < (w["top"] + w["bottom"]) / 2 < box[3]]
    beside = [w for w in rows if (w["x0"] + w["x1"]) / 2 < box[0] or w["x0"] > box[2]]
    return len(beside) > 0.15 * len(rows)


def _edges(image, level: _Level, scale: float) -> list[dict[str, Any]]:
    import cv2
    import numpy as np

    height, width = image.shape[:2]
    grey = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2GRAY)
    # The same shift as for the words, for the picture.
    matrix = np.array(
        [
            [1, level.slope, -level.slope * level.y],
            [-level.slope, 1, level.slope * level.x],
        ]
    )
    grey = cv2.warpAffine(grey, matrix, (width, height), borderValue=255)
    dark = cv2.adaptiveThreshold(
        grey, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 12
    )
    edges = []
    long = int(28 * scale)
    for across in (True, False):
        # Bridges small gaps, then keeps only what is long and straight.
        near = (int(3 * scale), 3) if across else (3, int(3 * scale))
        kernel = (long, 1) if across else (1, int(0.6 * long))
        closed = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones(near[::-1], np.uint8))
        straight = cv2.morphologyEx(
            closed, cv2.MORPH_OPEN, np.ones(kernel[::-1], np.uint8)
        )
        _, _, boxes, _ = cv2.connectedComponentsWithStats(straight)
        for x, y, w, h, _ in boxes[1:]:
            if (h if across else w) > 5 * scale:
                continue  # a shaded area or a picture
            x0, x1, top, bottom = (float(v) / scale for v in (x, x + w, y, y + h))
            if across:
                top = (top + bottom) / 2
            else:
                x0 = (x0 + x1) / 2
            edges.append(
                _edge(x0, top, x1=x1) if across else _edge(x0, top, bottom=bottom)
            )
    return edges


def _texts(table, words: Sequence[dict]) -> list[list[str | None]]:
    """What stands in each cell, line by line."""
    rows: list[list[str | None]] = []
    for row in table.rows:
        texts: list[str | None] = []
        for box in row.cells:
            if box is None:
                texts.append(None)
                continue
            inside = [
                w
                for w in words
                if box[0] <= (w["x0"] + w["x1"]) / 2 <= box[2]
                and box[1] <= (w["top"] + w["bottom"]) / 2 <= box[3]
            ]
            texts.append(_in_lines(inside))
        rows.append(texts)
    return rows


def _in_lines(words: list[dict]) -> str:
    words = sorted(words, key=lambda w: w["top"] + w["bottom"])
    lines: list[list[dict]] = [words[:1]] if words else []
    for before, word in pairwise(words):
        height = min(before["bottom"] - before["top"], word["bottom"] - word["top"])
        apart = (word["top"] + word["bottom"] - before["top"] - before["bottom"]) / 2
        if apart > 0.5 * height:
            lines.append([])
        lines[-1].append(word)
    return "\n".join(
        " ".join(w["text"] for w in sorted(line, key=lambda w: w["x0"]))
        for line in lines
    )
