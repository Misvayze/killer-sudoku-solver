"""Locate and straighten a 9×9 board, then recover cages from their dashed edges."""

from itertools import combinations
from pathlib import Path
from typing import BinaryIO

import numpy as np
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from scipy import ndimage as ndi

from .errors import PuzzleError

CELL = 116
SIDE = 9 * CELL
MAX_PIXELS = 24_000_000


def load_image(source: Path | str | BinaryIO) -> Image.Image:
    try:
        with Image.open(source) as original:
            if original.width * original.height > MAX_PIXELS:
                raise PuzzleError("Слишком большое изображение. Максимум 24 Мп.")
            image = ImageOps.exif_transpose(original)
            image.thumbnail((2400, 2400))
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            background.alpha_composite(rgba)
            return background.convert("RGB")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise PuzzleError("Не удалось прочитать изображение.") from exc


def _major_lines(density: np.ndarray) -> list[tuple[float, int, int]]:
    """Score spans with four strong, equally spaced lines (the 3×3 boxes)."""
    active = density > max(0.16, density.max() * 0.47)
    labels, count = ndi.label(active)
    if count > 90:
        raise PuzzleError("Слишком много линий. Обрежь изображение ближе к полю.")
    peaks = []
    for segment in ndi.find_objects(labels):
        indices = np.arange(segment[0].start, segment[0].stop)
        peaks.append(round(np.average(indices, weights=density[indices])))

    candidates = []
    for start, end in combinations(peaks, 2):
        span = end - start
        if span < 0.32 * len(density):
            continue
        targets = np.linspace(start, end, 4)
        matched = [min(peaks, key=lambda p: abs(p - target)) for target in targets]
        error = max(abs(p - t) for p, t in zip(matched, targets)) / span
        if len(set(matched)) == 4 and error < 0.016:
            strength = float(np.mean(density[matched]))
            candidates.append((strength * span * (1 - 10 * error), start, end))
    if not candidates:
        raise PuzzleError("Не нашёл сетку 9×9. Пришли прямой снимок со всеми краями поля.")
    return candidates


def _straight_grid(image: Image.Image, dark: np.ndarray) -> Image.Image:
    columns = _major_lines(dark.mean(axis=0))
    rows = _major_lines(dark.mean(axis=1))
    squares = (
        (sx * sy, (left, top, right, bottom))
        for sx, left, right in columns
        for sy, top, bottom in rows
        if 0.92 < (right - left) / (bottom - top) < 1.08
    )
    best = max(squares, default=None)
    if best is None:
        raise PuzzleError("Не нашёл квадратное поле. Сними его прямо сверху.")
    left, top, right, bottom = best[1]
    kx, ky = image.width / dark.shape[1], image.height / dark.shape[0]
    bounds = (round(left * kx), round(top * ky), round(right * kx) + 1, round(bottom * ky) + 1)
    return image.crop(bounds).resize((SIDE, SIDE), Image.Resampling.LANCZOS)


def _aligned(grid: Image.Image) -> bool:
    """All four block lines must run across the board in both directions."""
    dark = np.asarray(grid.convert("L")) < 138
    for axis in (0, 1):
        density = dark.mean(axis=axis)
        for position in (0, 3 * CELL, 6 * CELL, SIDE - 1):
            if density[max(0, position - 4):position + 5].max() < 0.8:
                return False
    return True


def _border(mask: np.ndarray, far: bool) -> tuple[float, float] | None:
    """Fit the centre of one frame line, ignoring corners and grid crossings."""
    height, width = mask.shape
    rows = np.arange(height // 4, 3 * height // 4)
    strips = mask[rows]
    if far:
        strips = strips[:, ::-1]
    start = strips.argmax(axis=1)
    # Measure only short runs. At intersections the ink continues into the grid.
    white_after_start = ~strips & (np.arange(width) > start[:, None])
    thickness = white_after_start.argmax(axis=1) - start
    valid = (thickness > 0) & (thickness < max(4, width // 70)) & (start < width // 4)
    valid &= strips.any(axis=1)
    if valid.sum() < rows.size // 2:
        return None
    centers = start + thickness / 2
    if far:
        centers = width - centers
    slope, offset = np.polyfit(rows[valid] + 0.5, centers[valid], 1)
    if abs(slope) > 0.5:
        return None
    return slope, offset


def _rectify(image: Image.Image, mask: np.ndarray, origin: tuple[int, int]) -> Image.Image | None:
    sides = [_border(view, far) for view in (mask, mask.T) for far in (False, True)]
    if any(side is None for side in sides):
        return None
    left, right, top, bottom = sides
    # Pillow maps output coordinates back to the original photo. Solve the
    # eight coefficients from the four intersections to resample only once.
    equations, targets = [], []
    for u, (x_slope, x_offset) in ((0.5, left), (SIDE - 0.5, right)):
        for v, (y_slope, y_offset) in ((0.5, top), (SIDE - 0.5, bottom)):
            x = (x_slope * y_offset + x_offset) / (1 - x_slope * y_slope)
            y = y_slope * x + y_offset
            x += origin[0]
            y += origin[1]
            equations.append([u, v, 1, 0, 0, 0, -u * x, -v * x])
            equations.append([0, 0, 0, u, v, 1, -u * y, -v * y])
            targets.extend((x, y))
    try:
        coefficients = np.linalg.solve(equations, targets)
    except np.linalg.LinAlgError:
        return None
    return image.transform((SIDE, SIDE), Image.Transform.PERSPECTIVE, coefficients,
                           Image.Resampling.BICUBIC, fillcolor="white")


def _tilted_grid(image: Image.Image, dark: np.ndarray) -> Image.Image | None:
    labels, _ = ndi.label(dark, structure=np.ones((3, 3)))
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0  # Background
    # The connected frame and block lines normally form the largest ink region.
    for _ in range(3):
        label = sizes.argmax()
        if sizes[label] < 90:
            break
        sizes[label] = 0
        component = labels == label
        rows = np.flatnonzero(component.any(axis=1))
        cols = np.flatnonzero(component.any(axis=0))
        x, y = cols[0], rows[0]
        width, height = cols[-1] - x + 1, rows[-1] - y + 1
        if min(width, height) < 90 or not 0.6 < width / height < 1.6:
            continue
        mask = component[y:y + height, x:x + width]
        grid = _rectify(image, mask, (x, y))
        if grid is not None and _aligned(grid):
            return grid
    return None


def _normalize_lighting(image: Image.Image) -> Image.Image:
    """Make strokes dark on a light background before detecting grid lines."""
    gray = image.convert("L")
    # Sample the centre to avoid treating dark margins as a dark board.
    sample = np.asarray(gray.resize((240, 240), Image.Resampling.BOX))[60:180, 60:180]
    middle, highlight = np.percentile(sample, (50, 99))
    if middle < 110 and highlight > middle + 50:
        image = ImageOps.invert(image)
        gray = image.convert("L")

    # A coarse local maximum estimates paper brightness without following
    # individual digits and dashes. Smooth the estimate before dividing.
    background = gray.resize((72, 72), Image.Resampling.BOX)
    background = background.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(1))
    if np.percentile(np.asarray(background), 10) >= 185:
        return image
    illumination = np.asarray(background.resize(image.size, Image.Resampling.BILINEAR))
    gain = 255.0 / np.maximum(illumination.astype(np.float32), 64)
    channels = [Image.fromarray(np.minimum(np.asarray(channel) * gain, 255).astype(np.uint8))
                for channel in image.split()]
    return Image.merge(image.mode, channels)


def _orient_grid(grid: Image.Image) -> Image.Image:
    """Find the clue corner across all cells and rotate once without interpolation."""
    gray = np.asarray(grid.convert("L"))
    scores = []
    for turns in range(4):
        cells = np.rot90(gray, turns).reshape(9, CELL, 9, CELL)
        # Skip the frame and the dashed outlines near each cell edge.
        corners = cells[:, 14:32, :, 14:32]
        scores.append(np.count_nonzero(corners < 125))
    best = int(np.argmax(scores))
    if best == 0 or scores[best] < 2 * sorted(scores)[-2]:
        return grid
    return grid.rotate(90 * best)


def _correct_perspective(image: Image.Image) -> Image.Image | None:
    gray = np.asarray(image.convert("L"))
    # A shadow can join the outer frame to the page edge. A stricter second
    # mask separates dark lines from the residual shadow.
    return _tilted_grid(image, gray < 160) or _tilted_grid(image, gray < 130)


def _locate_grid(image: Image.Image) -> Image.Image:
    preview = image.copy()
    preview.thumbnail((1500, 1500))
    dark = np.asarray(preview.convert("L")) < 138
    try:
        straight = _straight_grid(image, dark)
    except PuzzleError:
        corrected = _correct_perspective(image)
        if corrected is None:
            raise
        return corrected
    if _aligned(straight):
        return straight
    return _correct_perspective(image) or straight


def extract_grid(image: Image.Image) -> Image.Image:
    """Return a uniformly lit, upright board with clues in the upper left."""
    return _orient_grid(_locate_grid(_normalize_lighting(image)))


def _has_dashes(gray: np.ndarray, cell: int, edge: int) -> bool:
    # Only sample the middle of the shared edge to avoid clue text and corners.
    along, across = cell * CELL, edge * CELL
    strip = gray[along + 31:along + 90, across - 16:across + 17]
    # Suppress interpolation ripples along solid grid lines after rectification.
    strip = ndi.uniform_filter1d(strip, size=3, axis=1)
    variation = ndi.gaussian_filter1d(strip, sigma=5, axis=0) - strip
    return float(np.percentile(variation, 80, axis=0).max()) >= 17


def find_cages(grid: Image.Image) -> list[tuple[int, ...]]:
    gray = np.asarray(grid.convert("L"), dtype=float)
    neighbors = [set() for _ in range(81)]
    for cell in range(81):
        row, col = divmod(cell, 9)
        if col < 8 and not _has_dashes(gray, row, col + 1):
            neighbors[cell].add(cell + 1)
            neighbors[cell + 1].add(cell)
        if row < 8 and not _has_dashes(gray.T, col, row + 1):
            neighbors[cell].add(cell + 9)
            neighbors[cell + 9].add(cell)

    cages = []
    unseen = set(range(81))
    while unseen:
        stack = [min(unseen)]
        cells = []
        while stack:
            cell = stack.pop()
            if cell in unseen:
                unseen.remove(cell)
                cells.append(cell)
                stack.extend(neighbors[cell])
        if len(cells) > 9:
            raise PuzzleError("Не удалось прочитать пунктир. В одной группе оказалось больше девяти клеток.")
        cages.append(tuple(sorted(cells)))
    return cages


def check_empty_cells(grid: Image.Image) -> None:
    gray = np.asarray(grid.convert("L"), dtype=float)
    for row, col in np.ndindex(9, 9):
        y, x = row * CELL, col * CELL
        center = gray[y + 30:y + 92, x + 29:x + 89]
        labels, _ = ndi.label(center < np.median(center) - 55)
        for component in ndi.find_objects(labels):
            height, width = (s.stop - s.start for s in component)
            if height >= 23 and width >= 4:
                raise PuzzleError(f"В строке {row+1}, столбце {col+1} уже есть отметка. Пришли пустое поле.")
