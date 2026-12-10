"""Find a straight 9×9 board and recover connected cages from their dashed edges."""

from itertools import combinations
from pathlib import Path
from typing import BinaryIO

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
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


def extract_grid(image: Image.Image) -> Image.Image:
    preview = image.copy()
    preview.thumbnail((1500, 1500))
    dark = np.asarray(preview.convert("L")) < 138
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
    kx, ky = image.width / preview.width, image.height / preview.height
    bounds = (round(left * kx), round(top * ky), round(right * kx) + 1, round(bottom * ky) + 1)
    return image.crop(bounds).resize((SIDE, SIDE), Image.Resampling.LANCZOS)


def _has_dashes(gray: np.ndarray, cell: int, edge: int) -> bool:
    # Only sample the middle of the shared edge to avoid clue text and corners.
    along, across = cell * CELL, edge * CELL
    strip = gray[along + 31:along + 90, across - 16:across + 17]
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
