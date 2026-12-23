from collections.abc import Sequence
from dataclasses import replace

from datalyst.pdf.geometry import is_box_inside, is_word_inside
from datalyst.pdf.layout.table_finder import find_tables
from datalyst.pdf.page_content import Box, Grid, PageContent


def find_tables_in_pictures(
    content: PageContent, picture_boxes: Sequence[Box]
) -> list[Grid]:
    """The tables that are pasted into a page as a picture."""
    words = [
        word
        for word in content.words
        if any(is_word_inside(word, picture) for picture in picture_boxes)
    ]
    ruled = [
        (grid, box)
        for grid, box in zip(content.ruled_grids, content.ruled_boxes, strict=True)
        if any(is_box_inside(box, picture) for picture in picture_boxes)
    ]
    only_pictures = replace(
        content,
        words=words,
        ruled_grids=[grid for grid, _ in ruled],
        ruled_boxes=[box for _, box in ruled],
    )
    return find_tables([only_pictures])
