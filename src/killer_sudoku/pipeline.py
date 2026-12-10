"""The shared photo-to-solution entry point used by the notebook, CLI and bot."""

from dataclasses import dataclass
from time import monotonic

from PIL import Image, ImageDraw, ImageFont

from .errors import ClueError
from .ocr import read_sums
from .solver import solve, validate_cages
from .vision import CELL, check_empty_cells, extract_grid, find_cages, load_image


@dataclass
class Solution:
    image: Image.Image
    values: list[int]
    groups: list[tuple[int, ...]]
    totals: list[int]

    def as_dict(self):
        return {
            "grid": [self.values[i:i + 9] for i in range(0, 81, 9)],
            "cages": [{"cells": list(group), "sum": total}
                      for group, total in zip(self.groups, self.totals)],
        }


def annotate(grid, values):
    image = grid.convert("RGB").copy()
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 56)
    except OSError:
        font = ImageFont.load_default(size=56)
    for cell, value in enumerate(values):
        row, col = divmod(cell, 9)
        center = ((col + 0.52) * CELL, (row + 0.57) * CELL)
        draw.text(center, str(value), font=font, anchor="mm",
                  fill="#173f75", stroke_width=1, stroke_fill="white")
    return image


def solve_image(source):
    """Accept a file path or binary file object and return an annotated Solution."""
    grid = extract_grid(load_image(source))
    check_empty_cells(grid)
    groups = find_cages(grid)
    deadline = monotonic() + 35
    try:
        totals = read_sums(grid, groups, ink_limit=95, deadline=deadline)
        validate_cages(groups, totals)
    except ClueError:
        # Re-read the pixels with a different threshold. Never invent the missing sum.
        totals = read_sums(grid, groups, ink_limit=80, deadline=deadline)
    values = solve(groups, totals)
    return Solution(annotate(grid, values), values, groups, totals)
