"""Reads scanned pages on this computer. No page leaves it."""

import importlib.util
import os
from collections.abc import Sequence
from itertools import pairwise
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
        from rapidocr import RapidOCR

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
            return Sheet(number, width / scale, height / scale, []), turn, 0.0
        level = _Level(found, image)
        words = [w for piece in found for w in _words(piece, level, scale)]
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

    edges = _edges(image, level, scale)
    sheet.rules = level_rules(edges)
    edges = merge_edges(edges, 5, 5, 6, 6)
    cells = intersections_to_cells(edges_to_intersections(edges, 6, 6))
    for boxes in cells_to_tables(cells) if cells else []:
        table = Table(None, boxes)
        add_drawn(sheet, table, _texts(table, sheet.words))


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
            x0, x1, top, bottom = x / scale, (x + w) / scale, y / scale, (y + h) / scale
            if across:
                top = bottom = (top + bottom) / 2
            else:
                x0 = x1 = (x0 + x1) / 2
            edges.append(
                {
                    "x0": x0,
                    "x1": x1,
                    "top": top,
                    "bottom": bottom,
                    "width": x1 - x0,
                    "height": bottom - top,
                    "orientation": "h" if across else "v",
                }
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
