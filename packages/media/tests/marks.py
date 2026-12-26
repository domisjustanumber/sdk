"""Test pictures that carry their number, so that a test can see which frame it got."""

import numpy as np

BITS = 12


def picture(number: int | None, width: int = 320, height: int = 240) -> np.ndarray:
    """An upright BGR picture with 12 bars for `number`, the same bars inverted, and four coloured quarters.

    `None` gives black.
    """
    image = np.zeros((height, width, 3), np.uint8)
    if number is None:
        return image
    y, x = np.mgrid[0:height, 0:width]
    image[...] = (70 + 30 * np.sin((x + 5 * number) / 9) + 30 * np.sin((y - 3 * number) / 7))[..., None]
    # four colours in the lower half: a turned or mirrored picture differs also when the bars are not read
    half, mid = height // 2, height * 3 // 4
    for rows, columns, colour in (
        (slice(half, mid), slice(0, width // 2), (0, 0, 110)),
        (slice(half, mid), slice(width // 2, None), (0, 110, 0)),
        (slice(mid, None), slice(0, width // 2), (110, 0, 0)),
        (slice(mid, None), slice(width // 2, None), (0, 110, 110)),
    ):
        image[rows, columns] += np.array(colour, np.uint8)
    bar, line = width // (BITS + 2), height // 8
    for bit in range(BITS):
        on = number >> bit & 1
        columns = slice(bar * (bit + 1), bar * (bit + 2))
        image[line : 2 * line, columns] = 230 if on else 25
        image[2 * line : 3 * line, columns] = 25 if on else 230
    return image


def read_number(image: np.ndarray) -> int | None:
    """The number of a BGR or RGB picture, or None when the bars are not there."""
    height, width = image.shape[:2]
    bar, line = width // (BITS + 2), height // 8
    grey = image.mean(axis=2)
    number = 0
    for bit in range(BITS):
        columns = slice(bar * (bit + 1) + bar // 3, bar * (bit + 2) - bar // 3)
        up = grey[line + line // 3 : 2 * line - line // 3, columns].mean()
        down = grey[2 * line + line // 3 : 3 * line - line // 3, columns].mean()
        if abs(up - down) < 100:
            return None
        number |= int(up > down) << bit
    return number
