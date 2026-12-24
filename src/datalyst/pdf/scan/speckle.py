import cv2
import numpy as np

LEAST_ROUGHNESS = 6
MOST_ROUGHNESS = 60


def remove_speckle(image: np.ndarray) -> np.ndarray:
    """Returns the same object if there is no speckle to remove."""
    if _is_black_and_white(image):
        return image
    roughness = _paper_roughness(image)
    if not LEAST_ROUGHNESS <= roughness < MOST_ROUGHNESS:
        return image
    grey = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    grey = cv2.fastNlMeansDenoising(grey, None, 2.2 * roughness, 5, 11)
    return cv2.cvtColor(grey, cv2.COLOR_GRAY2RGB)


def _is_black_and_white(image: np.ndarray) -> bool:
    """Such a picture shows grey as dots. They are not speckle."""
    return float(((image < 16) | (image > 239)).mean()) > 0.9


def _paper_roughness(image: np.ndarray) -> float:
    # Most of a page is paper, so the letters don't change the median.
    return float(np.median(cv2.absdiff(image, cv2.medianBlur(image, 3))))
