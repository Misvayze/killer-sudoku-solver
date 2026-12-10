"""Killer Sudoku screenshot recognition and constraint solving."""

from .errors import OcrUnavailable, PuzzleError
from .pipeline import Solution, solve_image
from .solver import solve

__all__ = ["OcrUnavailable", "PuzzleError", "Solution", "solve", "solve_image"]
