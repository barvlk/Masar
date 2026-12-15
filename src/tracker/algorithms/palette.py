"""The main colors of a picture, found with K-Means clustering.

Every pixel is a point in a 3D "color room": red, green and blue are its three
coordinates. Pixels of similar color sit close together and form clumps.
K-Means finds K clumps and returns the center (the average color) of each one,
with its share of the picture. Those are the picture's main colors.

The steps:
1. Start with K centers (see _initial_centers).
2. Send every pixel to its nearest center.
3. Move every center to the average of the pixels it got.
4. Repeat 2 and 3 until the centers stop moving (or MAX_ROUNDS is reached).

Pure function: a list of pixels in, a list of colors out. Shrinking the picture
(a few thousand pixels are plenty) is done by the caller with Pillow, so this
file never touches images or files and is easy to test.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from tracker.algorithms.contrast import RGB

DEFAULT_COLORS = 5  # fewer mixes colors into a muddy average, more gives near-duplicates
MAX_ROUNDS = 20  # K-Means usually settles in a few rounds; this is only a safety stop

# While the algorithm runs, centers are averages, so they have decimals: (120.5, 30.25, 77.0).
Point = tuple[float, float, float]


@dataclass(frozen=True)
class Swatch:
    """One main color of the picture and how much of the picture it covers (0 to 1)."""

    color: RGB
    share: float


def extract_palette(
    pixels: Sequence[RGB], count: int = DEFAULT_COLORS, max_rounds: int = MAX_ROUNDS
) -> list[Swatch]:
    """Return up to `count` main colors of `pixels`, the biggest share first.

    Fewer colors come back when the picture has fewer different colors than `count`.
    An empty list of pixels gives an empty palette. The same pixels always give the
    same answer (no randomness), so the colors don't change every time a page loads.
    """
    if count < 1:
        raise ValueError("count must be at least 1")
    if not pixels:
        return []

    centers = _initial_centers(pixels, count)
    for _ in range(max_rounds):
        groups = _group_by_nearest(pixels, centers)
        # A center that got no pixels stays where it is (there is no average of nothing).
        moved = [
            _mean(group) if group else center for group, center in zip(groups, centers, strict=True)
        ]
        if moved == centers:  # nothing moved: the clumps are found
            break
        centers = moved

    groups = _group_by_nearest(pixels, centers)
    swatches = [
        Swatch(color=_to_rgb(center), share=len(group) / len(pixels))
        for center, group in zip(centers, groups, strict=True)
        if group  # an empty center is not a color of the picture
    ]
    # Biggest share first. Equal shares are ordered by color, so the order is always the same.
    swatches.sort(key=lambda swatch: (-swatch.share, swatch.color))
    return swatches


def _initial_centers(pixels: Sequence[RGB], count: int) -> list[Point]:
    """Pick the starting centers, spread out over the picture's colors ("farthest point").

    The first center is the first pixel. Each next one is the color FARTHEST from all
    the centers picked so far. Usual K-Means starts at random, which gives a slightly
    different palette on every run; this way the answer is always the same.
    """
    # Each different color once, in the order it first appears (dict keeps order).
    distinct = list(dict.fromkeys(pixels))
    if len(distinct) <= count:
        return [_to_point(color) for color in distinct]

    centers = [_to_point(distinct[0])]
    # For every color: its distance to the NEAREST center so far. Kept up to date,
    # so each new pick costs one pass over the colors instead of one pass per center.
    nearest = [_distance_squared(_to_point(color), centers[0]) for color in distinct]
    while len(centers) < count:
        farthest = max(range(len(distinct)), key=nearest.__getitem__)
        new_center = _to_point(distinct[farthest])
        centers.append(new_center)
        for index, color in enumerate(distinct):
            nearest[index] = min(nearest[index], _distance_squared(_to_point(color), new_center))
    return centers


def _group_by_nearest(pixels: Sequence[RGB], centers: list[Point]) -> list[list[RGB]]:
    """Return one list per center, holding the pixels nearest to that center."""
    groups: list[list[RGB]] = [[] for _ in centers]
    for pixel in pixels:
        groups[_nearest(_to_point(pixel), centers)].append(pixel)
    return groups


def _nearest(point: Point, centers: list[Point]) -> int:
    """Return the index of the center closest to `point` (the first one on a tie)."""
    best_index = 0
    best_distance = _distance_squared(point, centers[0])
    for index in range(1, len(centers)):
        distance = _distance_squared(point, centers[index])
        if distance < best_distance:  # "<", not "<=": on a tie the earlier center wins
            best_index, best_distance = index, distance
    return best_index


def _distance_squared(first: Point, second: Point) -> float:
    """Return the straight-line distance between two colors, squared.

    The real distance is the square root of this. We only ever COMPARE distances,
    and the bigger of two distances also has the bigger square, so the slow
    square root can be skipped.
    """
    return (first[0] - second[0]) ** 2 + (first[1] - second[1]) ** 2 + (first[2] - second[2]) ** 2


def _mean(colors: list[RGB]) -> Point:
    """Return the average color of a non-empty list (each channel averaged on its own)."""
    size = len(colors)
    return (
        sum(color[0] for color in colors) / size,
        sum(color[1] for color in colors) / size,
        sum(color[2] for color in colors) / size,
    )


def _to_point(color: RGB) -> Point:
    """Turn a 0-255 color into a point with decimals, the form the centers use."""
    return (float(color[0]), float(color[1]), float(color[2]))


def _to_rgb(point: Point) -> RGB:
    """Round a center back to a real color: whole numbers from 0 to 255."""
    red, green, blue = (min(255, max(0, round(channel))) for channel in point)
    return (red, green, blue)
