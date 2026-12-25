from collections import defaultdict
from collections.abc import Sequence
from itertools import pairwise

from datalyst.pdf.layout.horizontal_rules import find_horizontal_rules
from datalyst.pdf.layout.patterns import UNKNOWN_LETTER
from datalyst.pdf.layout.ruled_tables import add_ruled_table
from datalyst.pdf.page_content import PageContent, Word

SPACE_WIDTH = 0.2
FEWEST_WRITTEN_SPACES = 3


def read_page_content(page, number: int) -> PageContent:
    page = page.filter(
        lambda item: item["object_type"] != "char" or not _is_slanted(item)
    )
    words = [
        {key: word[key] for key in ("text", "x0", "x1", "top", "bottom")}
        for word in page.extract_words(
            x_tolerance_ratio=SPACE_WIDTH, use_text_flow=False
        )
    ]
    _mark_words_without_space_before(words, page.chars)
    content = PageContent(number, page.width, page.height, words)
    content.horizontal_rules = find_horizontal_rules(page.edges)
    for table in page.find_tables():
        texts = table.extract(x_tolerance_ratio=SPACE_WIDTH)
        add_ruled_table(content, table, texts)
    return content


def unknown_letter_share(text: str) -> float:
    unknown = len(UNKNOWN_LETTER.findall(text))
    known = len("".join(UNKNOWN_LETTER.sub("", text).split()))
    return unknown / (unknown + known) if unknown else 0.0


def _is_slanted(character: dict) -> bool:
    """A watermark such as DRAFT, printed across the page."""
    a, b = abs(character["matrix"][0]), abs(character["matrix"][1])
    return min(a, b) > 0.1 * max(a, b)


def _mark_words_without_space_before(
    words: Sequence[Word], characters: Sequence[dict]
) -> None:
    """Programs write the spaces inside a cell, but none between two cells. That parts
    columns however close they are."""
    spaces_by_height = _middles_of_spaces_by_height(characters)
    words_by_height: dict[int, list[Word]] = defaultdict(list)
    for word in words:
        words_by_height[_height_step(word)].append(word)

    written_spaces = 0
    words_without_space: list[Word] = []
    for step, row in words_by_height.items():
        spaces = [
            x for near in (step - 1, step, step + 1) for x in spaces_by_height[near]
        ]
        for before, word in pairwise(sorted(row, key=lambda word: word["x0"])):
            if any(before["x1"] - 1 <= x <= word["x0"] + 1 for x in spaces):
                written_spaces += 1
            else:
                words_without_space.append(word)
    # Some programs never write spaces. Then a missing one says nothing.
    if written_spaces >= FEWEST_WRITTEN_SPACES:
        for word in words_without_space:
            word["no_space_before"] = True


def _middles_of_spaces_by_height(characters: Sequence[dict]) -> dict[int, list[float]]:
    middles: dict[int, list[float]] = defaultdict(list)
    for character in characters:
        if character["text"].isspace():
            middle = (character["x0"] + character["x1"]) / 2
            middles[_height_step(character)].append(middle)
    return middles


def _height_step(item: dict) -> int:
    return round((item["top"] + item["bottom"]) / 4)
