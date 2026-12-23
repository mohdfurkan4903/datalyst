import importlib.util

READABLE_PAGE_SCORE = 0.85
CONFIDENT_WORD_SCORE = 0.8


def is_scan_reading_installed() -> bool:
    return all(importlib.util.find_spec(name) for name in ("rapidocr", "onnxruntime"))
