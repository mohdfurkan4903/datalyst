"""Reads scanned pages on this computer. No page leaves it."""

import importlib.util
import os
from collections.abc import Callable, Sequence
from itertools import pairwise
from statistics import median
from typing import Any

from datalyst.pdf.layout import Sheet, add_drawn, level_rules

# Below this the page is probably the wrong way round, or not in Latin letters
# or Chinese.
READABLE = 0.85
SURE = 0.8  # below this a word is shown to the person as hard to read
THREADS = 4
SPECKLE = 6  # of 255: how far the dots of plain paper are from their neighbours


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
        # The model sees a page made smaller: nothing is left of the letters on a
        # strip like that, and it can't take one at all.
        if max(picture.size) > 40 * min(picture.size):
            some = int((image.min(axis=2) < 128).sum()) > 20
            width, height = (v / scale for v in picture.size)
            return Sheet(number, width, height, []), 0, 0.0 if some else 1.0
        calm = _calm(image)
        found, turn = self._upright(calm)
        if calm is not image:
            # The dots of a printed picture look like speckle, but hold the letters.
            image = np.rot90(image, -turn // 90)
            calm = np.rot90(calm, -turn // 90)
            plain = self._read(np.ascontiguousarray(image))
            if _score(plain) > _score(found) + 0.004 and (
                _letters(plain) > 0.95 * _letters(found)
            ):
                found = plain
            else:
                image = calm
        else:
            image = np.rot90(image, -turn // 90)
        height, width = image.shape[:2]
        if not found:
            # The back of a sheet: nothing was missed.
            blank = float((image.min(axis=2) < 128).mean()) < 0.003
            empty = Sheet(number, width / scale, height / scale, [])
            return empty, turn, 1.0 if blank else 0.0
        printed = _printed(found, image, self._mirrored)
        kept = {id(piece["box"]) for piece in printed}
        left_out = [p["text"] for p in found if id(p["box"]) not in kept]
        found = printed
        level = _Level(found, image)
        words = [
            {**w, "piece": i}
            for i, piece in enumerate(found)
            for w in _words(piece, level, scale)
        ]
        sheet = Sheet(number, width / scale, height / scale, words)
        sheet.left_out = left_out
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
        """What is on the picture. A long one, such as a till receipt, is read in
        parts: the model would see it much smaller, and take gigabytes for it."""
        import numpy as np

        height, width = image.shape[:2]
        if max(height, width) <= 4 * min(height, width):
            return self._part(image)
        found = []
        down = height > width
        for start, end in _parts(image if down else image.swapaxes(0, 1)):
            move = (0, start) if down else (start, 0)
            part = image[start:end] if down else image[:, start:end]
            for piece in self._part(np.ascontiguousarray(part)):
                piece["box"] = np.asarray(piece["box"], dtype=float) + move
                piece["words"] = [
                    (text, score, (np.asarray(box, dtype=float) + move).tolist())
                    for text, score, box in piece["words"]
                ]
                found.append(piece)
        return found

    def _part(self, image) -> list[dict]:
        # The engine keeps what it was last asked for: _mirrored asks for less.
        result = self._engine(
            image, use_det=True, use_cls=False, use_rec=True, return_word_box=True
        )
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

    def _mirrored(self, part) -> float:
        """How well a piece of the page can be read in a mirror, from 0 to 1."""
        import numpy as np

        result = self._engine(
            np.ascontiguousarray(part[:, ::-1]),
            use_det=False,
            use_cls=False,
            use_rec=True,
            return_word_box=False,
        )
        return float(result.scores[0]) if result.scores else 0.0


def _printed(found: list[dict], image, mirrored: Callable[[Any], float]) -> list[dict]:
    """Leaves out what shows through from the back of a thin sheet: far paler than the
    rest, and easier to read in a mirror. Faint print is not, and stays. A 0 or a 101
    looks the same in a mirror: it stays as well, to be shown as hard to read."""
    import numpy as np

    parts, ink = [], []
    for piece in found:
        box = np.asarray(piece["box"]).astype(int)
        (x0, y0), (x1, y1) = box.min(axis=0).clip(0), box.max(axis=0)
        parts.append(image[y0 : y1 + 1, x0 : x1 + 1])
        # Without its edges, where the next rows can reach in.
        edge = len(parts[-1]) // 4
        dots = parts[-1][edge : len(parts[-1]) - edge].mean(axis=2)
        ink.append(
            float(np.subtract(*np.percentile(dots, (90, 3)))) if dots.size else 0
        )
    # The back can have more on it than the front: its texts are not the usual ones.
    dark = float(np.percentile(ink, 85))
    better = {
        i: mirrored(part) - found[i]["score"]
        for i, part in enumerate(parts)
        if ink[i] < 0.35 * dark and part.size
    }
    sure = [i for i, much in better.items() if much > 0.1]
    # A digit or two can look like others in a mirror: they prove nothing.
    if not any(len(found[i]["text"].strip()) > 2 for i in sure):
        return found
    kept = []
    for i, piece in enumerate(found):
        if i in better and i not in sure:
            # Next to texts from the back, and it could be either.
            much = better[i]
            letters = any(c.isalpha() for c in piece["text"])
            if much > 0.02 and letters and len(sure) > 2:
                continue
            if much > -0.02:
                piece = _unsure(piece)
        if i not in sure:
            kept.append(piece)
    return kept


def _unsure(piece: dict) -> dict:
    low = SURE - 0.1
    words = [(text, min(score, low), box) for text, score, box in piece["words"]]
    return {**piece, "score": min(piece["score"], low), "words": words}


def _parts(image) -> list[tuple[int, int]]:
    """Where to cut a long picture: at the emptiest place near every third width."""
    import numpy as np

    height, width = image.shape[:2]
    step = max(3 * width, 800)
    grey = image.mean(axis=2)
    # Without the lines between columns, which are dark all the way.
    clear = np.percentile(grey, 40, axis=0) > np.percentile(grey, 80) - 60
    grey = grey[:, clear] if clear.mean() > 0.5 else grey
    ink = np.ptp(np.percentile(grey, (2, 90), axis=1), axis=0)
    # The middle of an empty stretch: a few dots on the way don't count.
    ink = np.convolve(ink, np.ones(9) / 9, mode="same")
    cuts = [0]
    while height - cuts[-1] > 1.4 * step:
        first = cuts[-1] + int(0.7 * step)
        cuts.append(first + int(ink[first : first + int(0.6 * step)].argmin()))
    return list(pairwise([*cuts, height]))


def _calm(image):
    """The picture without the speckle of a dim photo or a poor scanner, which hides
    the lines of a table and glues texts together."""
    import cv2
    import numpy as np

    # Dots are all that a picture in only black and white has for grey.
    if float(((image < 16) | (image > 239)).mean()) > 0.9:
        return image
    # The paper is most of a page: letters don't count in the median.
    rough = float(np.median(cv2.absdiff(image, cv2.medianBlur(image, 3))))
    if not SPECKLE <= rough < 10 * SPECKLE:
        return image
    # Averages places that look alike, so the edges of the letters stay sharp.
    grey = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    grey = cv2.fastNlMeansDenoising(grey, None, 2.2 * rough, 5, 11)
    return cv2.cvtColor(grey, cv2.COLOR_GRAY2RGB)


def _letters(found: list[dict]) -> int:
    return sum(len(f["text"]) for f in found)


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
        self.bend: _Bend | None = None
        self.bend = _Bend.of(
            [[self.point(float(x), float(y)) for x, y in f["box"]] for f in found],
            width,
            height,
        )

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

    def point(self, x, y):
        slope = self.slope + self.change * (y - self.y)
        x, y = x + self.slope * (y - self.y), y - slope * (x - self.x)
        return x, y - self.bend.at(x, y) if self.bend else y

    def picture(self, grey):
        """The picture, moved the same way as the words."""
        import cv2
        import numpy as np

        height, width = grey.shape
        # How far each dot moves. It changes slowly: every 16th is enough, at the
        # places where cv2.resize takes them to be.
        columns, rows = max(2, width // 16), max(2, height // 16)
        across = (np.arange(columns) + 0.5) * width / columns - 0.5
        down = (np.arange(rows) + 0.5) * height / rows - 0.5
        x, y = np.meshgrid(across, down)
        from_x, from_y = x.copy(), y.copy()
        for _ in range(4):
            there_x, there_y = self.point(from_x, from_y)
            from_x += x - there_x
            from_y += y - there_y
        shifts = [
            cv2.resize(m.astype(np.float32), (width, height))
            for m in (from_x - x, from_y - y)
        ]
        shifts[0] += np.arange(width, dtype=np.float32)
        shifts[1] += np.arange(height, dtype=np.float32)[:, None]
        return cv2.remap(grey, *shifts, cv2.INTER_LINEAR, borderValue=255)


class _Bend:
    """How far a page that curls, or a book lying open, moves each place up or down.
    The lines of text show it: they were level when they were printed."""

    def __init__(self, width: float, height: float, reach: tuple) -> None:
        self.half = (width / 2, height / 2)
        self.reach = reach  # nothing is known outside the text
        self.terms: Any = None

    @classmethod
    def of(cls, boxes: list, width: int, height: int) -> "_Bend | None":
        import numpy as np

        box = np.array(boxes, dtype=float).reshape(-1, 4, 2)
        left, right = (box[:, 0] + box[:, 3]) / 2, (box[:, 1] + box[:, 2]) / 2
        # A stamp or a watermark written across the page says nothing about it.
        along = right - left
        level = np.abs(along[:, 1]) < 0.2 * along[:, 0] + 3
        box, left, right = box[level], left[level], right[level]
        if len(box) < 12:
            return None
        tall = float(np.median(box[:, 3, 1] - box[:, 0, 1]))
        ends = np.concatenate([left, right])
        reach = (*ends.min(axis=0), *ends.max(axis=0))
        flat, bend = cls(width, height, reach), cls(width, height, reach)
        starts = bend._shape(left[:, 0], left[:, 1])
        stops = bend._shape(right[:, 0], right[:, 1])
        flat.terms = bend.terms = np.zeros(starts.shape[1])
        inside = right[:, 0] - left[:, 0] > 2 * tall
        links: list[tuple[int, int]] = []
        # The tilt of each text first, then its neighbours, near ones before far
        # ones: a guess across the page could land on the next line.
        for reach_out in (0, 4, 10, 25, 1000, 1000, 1000):
            links = _neighbours(
                left, right, starts, stops, bend.terms, tall, reach_out * tall
            )
            a, b = (np.array(links, dtype=int).reshape(-1, 2)).T
            shapes = np.concatenate([(stops - starts)[inside], starts[b] - stops[a]])
            steps = np.concatenate(
                [(right - left)[inside, 1], left[b, 1] - right[a, 1]]
            )
            hold = np.eye(shapes.shape[1]) * 1e-4 * max(1, len(shapes))
            bend.terms = np.linalg.solve(shapes.T @ shapes + hold, shapes.T @ steps)
        if len(links) < 8:
            return None
        moved = bend.at(ends[:, 0], ends[:, 1])
        # A flat page stays as it is: its boxes are never quite level either.
        if float(np.ptp(moved)) < 0.35 * tall:
            return None
        if not bend.possible():
            return None
        before = np.abs(steps)
        after = np.abs(steps - shapes @ bend.terms)
        if after.mean() >= 0.7 * before.mean():
            return None
        # Rows that were on one line stay there: else each column was only printed a
        # little higher or lower than the one beside it.
        centres = (left + right) / 2
        flat = centres[:, 1] - bend.at(centres[:, 0], centres[:, 1])
        return bend if _in_rows(flat, tall) > _in_rows(centres[:, 1], tall) else None

    def possible(self) -> bool:
        """Whether paper can lie that way: no line climbs steeply, and none comes
        near the next one."""
        import numpy as np

        x0, y0, x1, y1 = self.reach
        across, down = np.linspace(x0, x1, 40), np.linspace(y0, y1, 40)
        moved = self.at(*np.meshgrid(across, down))
        steep = np.abs(np.diff(moved, axis=1)).max() / max(1.0, across[1] - across[0])
        close = np.abs(np.diff(moved, axis=0)).max() / max(1.0, down[1] - down[0])
        return bool(steep < 0.35 and close < 0.35)

    def _shape(self, x, y):
        import numpy as np

        u = (np.clip(x, self.reach[0], self.reach[2]) / self.half[0]) - 1
        v = (np.clip(y, self.reach[1], self.reach[3]) / self.half[1]) - 1
        return np.stack(
            [u**i * v**j for i in range(1, 6) for j in range(3 if i < 4 else 2)],
            axis=-1,
        )

    def at(self, x, y):
        return self._shape(x, y) @ self.terms


def _in_rows(middles, tall: float) -> float:
    """How well the texts stand in rows: many small steps from one to the next."""
    import numpy as np

    return float(np.exp(-((np.diff(np.sort(middles)) / (0.3 * tall)) ** 2)).sum())


def _neighbours(
    left, right, starts, stops, terms, tall: float, most: float
) -> list[tuple[int, int]]:
    """The texts next to each other on one line, as far as the bend is known."""
    import numpy as np

    begin, end = left[:, 1] - starts @ terms, right[:, 1] - stops @ terms
    gap = left[None, :, 0] - right[:, None, 0]
    apart = np.abs(begin[None, :] - end[:, None])
    far = np.where(
        (gap > -tall) & (gap < most) & (apart < 0.5 * tall), gap + 4 * apart, np.inf
    )
    np.fill_diagonal(far, np.inf)
    after, before = far.argmin(axis=1), far.argmin(axis=0)
    return [
        (i, int(j))
        for i, j in enumerate(after)
        if np.isfinite(far[i, j]) and before[j] == i
    ]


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
    # From the middle outwards: with too little text to tell, the page stays as it is.
    middle = steps[len(steps) // 2]
    for step in sorted(steps, key=lambda step: abs(step - middle)):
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
        if not _of_words(edge, sheet.words) and not _made_of_letters(edge, sheet.words)
    ]
    edges = _mended(edges, sheet.words)
    sheet.rules = level_rules(edges)
    edges = merge_edges(edges, 5, 5, 6, 6)
    cells = intersections_to_cells(edges_to_intersections(edges, 6, 6))
    for boxes in cells_to_tables(cells) if cells else []:
        table = Table(None, boxes)
        if _cut_short(table.bbox, sheet.words) or _goes_on(table.bbox, edges):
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
    return [*level, *_closed(level, upright), *upright]


def _closed(level: list[dict], upright: list[dict]) -> list[dict]:
    """The upper and lower side of a table where the scan lost them: the lines
    between its columns end there. Without them the rows outside would be lost.
    Only where the lines between the rows are there, all the way across."""
    sides = []
    for end in ("top", "bottom"):
        for row in _rows([e for e in upright if e["height"] > 6 * GAP], end):
            if len(row) < 3:
                continue
            x0, x1 = min(e["x0"] for e in row), max(e["x0"] for e in row)
            at = median(e[end] for e in row)
            first, last = min(e["top"] for e in row), max(e["bottom"] for e in row)
            within = [
                e
                for e in level
                if first - 4 < e["top"] < last + 4 and e["x1"] > x0 and e["x0"] < x1
            ]
            whole = []
            lines = _rows(within, "top")
            for line in lines:
                seen = sum(min(x1, e["x1"]) - max(x0, e["x0"]) for e in line)
                if seen > 0.8 * (x1 - x0):
                    whole.append(median(e["top"] for e in line))
            gaps = [b - a for a, b in pairwise(sorted(whole))]
            if len(gaps) < 3 or len(whole) < 0.8 * len(lines):
                continue
            away = min(abs(at - top) for top in whole)
            if 4 < away < 3.5 * median(gaps):
                sides.append(_edge(x0, at, x1=x1))
    return sides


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


def _of_words(edge: dict, words: Sequence[dict]) -> bool:
    """Whether the "line" runs through words for much of its length: then it is made
    of their letters. Where rows are close, a word or two can touch a drawn one."""
    through = 0.0
    for word in words:
        tall, wide = word["bottom"] - word["top"], word["x1"] - word["x0"]
        if edge["orientation"] == "h":
            inside = (
                word["top"] + 0.1 * tall < edge["top"] < word["bottom"] - 0.1 * tall
            )
            shared = min(edge["x1"], word["x1"]) - max(edge["x0"], word["x0"])
            through += shared if inside and shared > 0.5 * wide else 0
        else:
            inside = word["x0"] + 1 < edge["x0"] < word["x1"] - 1
            shared = min(edge["bottom"], word["bottom"]) - max(edge["top"], word["top"])
            through += shared if inside and shared > 0.5 * tall else 0
    return through > 0.3 * (edge["width"] + edge["height"])


def _made_of_letters(edge: dict, words: Sequence[dict]) -> bool:
    """Whether the upright "line" is the sides of digits under each other, with
    space between them. A drawn line has none."""
    if edge["orientation"] == "h" or edge["solid"] > 0.85:
        return False
    beside = [
        w
        for w in words
        if w["x0"] - 2 < edge["x0"] < w["x1"] + 2
        and edge["top"] < (w["top"] + w["bottom"]) / 2 < edge["bottom"]
    ]
    # A pale line that was drawn stands beside few of the texts along it.
    along = sum(3.5 * (w["bottom"] - w["top"]) for w in beside)
    return along >= edge["bottom"] - edge["top"]


def _goes_on(box, edges: Sequence[dict]) -> bool:
    """Whether the lines between the columns run on, far past the box: then it is
    only the names of a table that has no lines between its rows."""
    x0, top, x1, bottom = box
    through = [
        e
        for e in edges
        if e["orientation"] == "v"
        and x0 - 4 < e["x0"] < x1 + 4
        and e["top"] < bottom - 4
        and e["bottom"] > top + 4
    ]
    on = [e for e in through if e["bottom"] - bottom > 2 * (bottom - top)]
    return len(on) >= 3 and len(on) > 0.6 * len(through)


def _cut_short(box, words: Sequence[dict]) -> bool:
    """Whether the rows go on beside the lines that were seen."""
    rows = [w for w in words if box[1] < (w["top"] + w["bottom"]) / 2 < box[3]]
    beside = [w for w in rows if (w["x0"] + w["x1"]) / 2 < box[0] or w["x0"] > box[2]]
    return len(beside) > 0.15 * len(rows)


def _edges(image, level: _Level, scale: float) -> list[dict[str, Any]]:
    import cv2
    import numpy as np

    grey = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2GRAY)
    grey = level.picture(grey)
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
            edge = _edge(x0, top, x1=x1) if across else _edge(x0, top, bottom=bottom)
            if not across:
                seen = dark[y : y + h, max(0, x - 1) : x + w + 1]
                edge["solid"] = float(seen.any(axis=1).mean())
            edges.append(edge)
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
