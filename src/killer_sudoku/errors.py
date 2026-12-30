"""Exceptions suitable for the CLI and the Telegram chat."""


class PuzzleError(ValueError):
    """A problem with the image, the clues or the puzzle itself."""


class OcrUnavailable(RuntimeError):
    """The host needs a working Tesseract installation."""


class ClueError(PuzzleError):
    """The photographed cage totals are missing or inconsistent."""


class NoSolution(PuzzleError):
    """A complete set of clues has no solution."""
