import pathlib
import re

import pytest

from classroom.services.photo_headcount import PhotoHeadcountService

PICTURE_DIR = pathlib.Path(__file__).resolve().parent
FILENAME_RE = re.compile(r"^(\d+)_students\.(jpg|jpeg|png|webp)$", re.IGNORECASE)


def _discover_test_images():
    """Find all `<number>_students.<ext>` images in `tests/picture_count/`."""
    cases = []
    for path in sorted(PICTURE_DIR.iterdir()):
        if not path.is_file():
            continue
        match = FILENAME_RE.match(path.name)
        if match:
            cases.append((path.name, path, int(match.group(1))))
    return cases


IMAGE_CASES = _discover_test_images()


@pytest.mark.parametrize(
    "filename,image_path,expected_count",
    IMAGE_CASES,
    ids=[case[0] for case in IMAGE_CASES],
)
def test_picture_headcount_matches_filename(filename, image_path, expected_count):
    """Verify PhotoHeadcountService matches the labeled student count within +/-1.

    - Sent to: PhotoHeadcountService.count_persons_in_memory
    - Input: Raw image bytes from tests/picture_count/<number>_students.<ext>
    - Expected Output: Detected integer count within +/-1 of <number>
    """
    image_bytes = image_path.read_bytes()
    detected = PhotoHeadcountService.count_persons_in_memory(image_bytes)
    assert abs(detected - expected_count) <= 1, (
        f"{filename}: expected {expected_count} (+/-1) students, detected {detected}"
    )
