import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")
pytest.importorskip("rapidocr")

from datalyst.pdf.scan.line_repair import missing_outer_lines
from datalyst.pdf.scan.long_page import (
    is_long,
    is_too_long_to_read,
    split_long_page,
)
from datalyst.pdf.scan.page_leveler import PageLeveler
from datalyst.pdf.scan.recognized_text import (
    RecognizedText,
    RecognizedWord,
    average_score,
)
from datalyst.pdf.scan.ruled_line import (
    group_by_place,
    horizontal_line,
    vertical_line,
)
from datalyst.pdf.scan.speckle import remove_speckle
from datalyst.pdf.scan.text_recognizer import turned_clockwise


def _white(height, width):
    return np.full((height, width, 3), 255, np.uint8)


def _corners(x0, top, x1, bottom):
    return [[x0, top], [x1, top], [x1, bottom], [x0, bottom]]


def test_long_pages_are_cut_between_the_texts():
    page = _white(4000, 400)
    for top in range(0, 4000, 40):
        page[top : top + 20, 50:350] = 0
    assert is_long(page) and not is_too_long_to_read(page)
    parts = split_long_page(page)
    assert parts[0][0] == 0 and parts[-1][1] == 4000 and len(parts) > 1
    for top, _ in parts[1:]:
        assert page[top].min() == 255


def test_a_strip_is_too_long_to_read():
    assert is_too_long_to_read(_white(4100, 100))


def test_speckle_is_removed_and_clean_pages_are_left_alone():
    page = _white(200, 200)
    page[90:110, 50:150] = 0
    assert remove_speckle(page) is page
    noise = np.random.default_rng(1).normal(180, 25, (200, 200))
    speckled = np.dstack([np.clip(noise, 0, 255).astype(np.uint8)] * 3)
    assert remove_speckle(speckled).std() < 0.7 * speckled.std()


def test_pictures_are_turned_clockwise():
    page = _white(20, 40)
    page[:5, :5] = 0
    turned = turned_clockwise(page, 90)
    assert turned.shape[:2] == (40, 20)
    assert turned[:5, -5:].max() == 0


def test_a_tilted_page_is_levelled():
    slope, page, texts = 0.05, _white(1000, 1000), []
    for top in range(100, 850, 60):
        left, right = int(top + slope * 100), int(top + slope * 900)
        corners = [[100, left], [900, right], [900, right + 20], [100, left + 20]]
        cv2.fillPoly(page, [np.array(corners, np.int32)], (0, 0, 0))
        texts.append(RecognizedText("Total assets of the year", 0.99, corners))
    leveler = PageLeveler(texts, page)
    _, left = leveler.level_point(100, 100 + slope * 100)
    _, right = leveler.level_point(900, 100 + slope * 900)
    assert abs(left - right) < 3


def test_missing_lines_around_a_table_are_added():
    columns = [vertical_line(x, 80, 500) for x in (50, 150, 250, 350)]
    rows = [horizontal_line(50, 350, y) for y in range(100, 481, 20)]
    assert [line["top"] for line in missing_outer_lines(rows, columns)] == [80, 500]


def test_lines_at_the_same_place_are_grouped():
    lines = [horizontal_line(0, 9, y) for y in (10, 11, 40)]
    assert [len(group) for group in group_by_place(lines, "top")] == [2, 1]


def test_scores_of_recognised_texts():
    word = RecognizedWord("Rent", 0.9, _corners(0, 0, 40, 10))
    text = RecognizedText("Rent", 0.9, _corners(0, 0, 40, 10), [word])
    doubtful = text.with_score_at_most(0.5)
    assert (doubtful.score, doubtful.words[0].score, text.score) == (0.5, 0.5, 0.9)
    assert average_score([text, doubtful]) == pytest.approx(0.7)
    assert average_score([]) == 0
    assert not text.is_taller_than_wide
    assert text.moved(5, 2).words[0].corners[0].tolist() == [5, 2]
