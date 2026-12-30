"""The shared photo-to-solution entry point used by the notebook, CLI and bot."""

from collections import Counter
from dataclasses import dataclass, field
from time import monotonic

from PIL import Image, ImageDraw, ImageFont

from .errors import ClueError, NoSolution, PuzzleError
from .ocr import Reading, read_clues
from .solver import COMBINATIONS, solve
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


def _combine(readings: tuple[Reading, ...]) -> Reading:
    """Rank actual observations by votes, then by the score for that value."""
    votes = Counter(r.value for r in readings if r.value is not None)
    options = list(votes)
    for reading in readings:
        for value in reading.alternatives:
            if value not in options:
                options.append(value)
    if not votes:
        return Reading(None, alternatives=tuple(options))
    scores = {value: max((r.confidence for r in readings
                          if r.value == value and r.confidence is not None), default=-1)
              for value in votes}
    best = max(votes, key=lambda value: (votes[value], scores[value]))
    options.remove(best)
    return Reading(best, scores[best] if scores[best] >= 0 else None, tuple(options))


@dataclass
class Review:
    grid: Image.Image
    groups: list[tuple[int, ...]]
    readings: list[Reading]
    confirmed: frozenset[int] = field(default_factory=frozenset)

    def next_index(self) -> int | None:
        values = [r.value for r in self.readings]
        gap = 405 - sum(values) if None not in values else 0

        def priority(index):
            clue = self.readings[index]
            # Use the gap to rank observed alternatives, never to invent a digit.
            fits = clue.value is not None and clue.value + gap in clue.alternatives
            return (clue.value is not None, not fits, not clue.alternatives,
                    clue.confidence if clue.confidence is not None else -1)

        pending = (i for i in range(len(self.groups)) if i not in self.confirmed)
        return min(pending, key=priority, default=None)

    def correct(self, index: int, value: int):
        if not 0 <= index < len(self.groups) or index in self.confirmed:
            raise ClueError("Эта группа недоступна для исправления.")
        size = len(self.groups[index])
        if type(value) is not int or (size, value) not in COMBINATIONS:
            low = size * (size + 1) // 2
            high = size * (19 - size) // 2
            raise ClueError(f"Для этой группы введи сумму от {low} до {high}.")
        # A failed Telegram send must leave the previous prompt usable on retry.
        updated = self.readings.copy()
        updated[index] = Reading(value)
        review = Review(self.grid, self.groups, updated, self.confirmed | {index})
        try:
            return review.solve()
        except (ClueError, NoSolution) as exc:
            if review.next_index() is None:
                raise ClueError("Проверь последнюю сумму или пришли новое фото.") from exc
            raise ReviewRequired(review, str(exc)) from exc

    def solve(self, seconds=20):
        totals = [clue.value for clue in self.readings]
        if None in totals:
            raise ClueError("Не удалось прочитать все суммы.")
        values = solve(self.groups, totals, seconds=seconds)
        return Solution(annotate(self.grid, values), values, self.groups, totals)


class ReviewRequired(ClueError):
    def __init__(self, review: Review, reason: str, index: int | None = None):
        self.review = review
        self.index = review.next_index() if index is None else index
        row, col = divmod(review.groups[self.index][0], 9)
        super().__init__(f"{reason} Проверь сумму в строке {row+1}, столбце {col+1}.")


def solve_image(source, *, review_cell: int | None = None):
    """Accept a file path or binary file object and return an annotated Solution."""
    grid = extract_grid(load_image(source))
    check_empty_cells(grid)
    groups = find_cages(grid)
    requested = None
    if review_cell is not None:
        requested = next((i for i, group in enumerate(groups) if review_cell in group), None)
        if requested is None:
            raise PuzzleError("Клетка должна находиться внутри поля 9×9.")
    deadline = monotonic() + 35
    history = []
    errors = {}
    # Share a search budget across retries. A sum of 405 can still be inconsistent.
    remaining = 20.0
    for ink_limit in (95, 140, 80):
        readings = read_clues(grid, groups, ink_limit=ink_limit, deadline=deadline)
        history.append(readings)
        key = tuple(r.value for r in readings)
        if None in key or key in errors:
            continue
        review = Review(grid, groups, readings)
        if requested is not None:
            raise ReviewRequired(review, "Проверка по запросу.", requested)
        start = monotonic()
        try:
            return review.solve(remaining)
        except (ClueError, NoSolution) as exc:
            errors[key] = str(exc)
            remaining -= monotonic() - start

    combined = [_combine(column) for column in zip(*history)]
    review = Review(grid, groups, combined)
    key = tuple(r.value for r in combined)
    if key.count(None) > len(groups) / 3:
        raise ClueError("Слишком много нечитаемых сумм. Пришли более чёткое фото или исходный файл.")
    if requested is not None:
        raise ReviewRequired(review, "Проверка по запросу.", requested)
    if key in errors:
        raise ReviewRequired(review, errors[key])
    try:
        return review.solve(remaining)
    except (ClueError, NoSolution) as exc:
        raise ReviewRequired(review, str(exc)) from exc
