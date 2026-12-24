import importlib.util

# A page below this is often the wrong way round, or not in Latin or Chinese letters.
READABLE_PAGE_SCORE = 0.85
CONFIDENT_WORD_SCORE = 0.8


def is_scan_reading_installed() -> bool:
    return all(importlib.util.find_spec(name) for name in ("rapidocr", "onnxruntime"))
