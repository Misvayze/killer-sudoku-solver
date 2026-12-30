"""Read clue sums in Tesseract TSV coordinates so a missing word cannot shift later sums."""

import csv
import os
import shutil
import subprocess
from dataclasses import dataclass
from io import BytesIO
from time import monotonic

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage as ndi

from .errors import ClueError, OcrUnavailable, PuzzleError
from .vision import CELL


def clue_patch(gray: np.ndarray, cell: int, ink_limit: int) -> Image.Image:
    row, col = divmod(cell, 9)
    y, x = row * CELL, col * CELL
    corner = gray[y + 3:y + 35, x + 2:x + 52]
    cutoff = min(ink_limit, float(np.percentile(corner, 80)) - 62)
    labels, _ = ndi.label(corner < cutoff)
    clean = np.zeros(corner.shape, dtype=bool)
    for number, bounds in enumerate(ndi.find_objects(labels), start=1):
        height, width = (s.stop - s.start for s in bounds)
        if 11 <= height <= 30 and 2 <= width <= 23:
            clean |= labels == number
    return Image.fromarray(np.where(clean, 0, 255).astype("uint8")).resize((150, 96))


def _tesseract(image, mode, deadline):
    executable = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if not executable:
        raise OcrUnavailable("Установи Tesseract с языком eng или укажи путь в TESSERACT_CMD.")
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise PuzzleError("Истекло время распознавания. Пришли более чёткий скриншот.")
    args = [executable, "stdin", "stdout", "-l", "eng", "--psm", str(mode),
            "-c", "tessedit_char_whitelist=0123456789", "tsv"]
    data = BytesIO()
    image.save(data, "PNG")
    try:
        result = subprocess.run(args, input=data.getvalue(), capture_output=True,
                                timeout=min(20, remaining), check=True)
    except subprocess.TimeoutExpired as exc:
        raise PuzzleError("Истекло время распознавания цифр.") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise OcrUnavailable("Не удалось запустить OCR. Проверь Tesseract и данные языка eng.") from exc
    return result.stdout.decode("utf-8").strip()


def _possible(text, size):
    if not text.isascii() or not text.isdigit() or len(text) > 2:
        return False
    return size * (size + 1) // 2 <= int(text) <= size * (19 - size) // 2


@dataclass(frozen=True)
class Reading:
    value: int | None
    confidence: float | None = None
    alternatives: tuple[int, ...] = ()


def _words(image, mode, deadline):
    tsv = _tesseract(image, mode, deadline)
    for word in csv.DictReader(tsv.splitlines(), delimiter="\t"):
        if word["level"] == "5" and (word.get("text") or "").isdigit():
            center = int(word["top"]) + int(word["height"]) // 2
            yield center, (int(word["left"]), word["text"], float(word["conf"]))


def _parse(parts, size):
    parts = sorted(parts)
    digits = "".join(text for _, text, _ in parts)
    if not _possible(digits, size):
        return Reading(None)
    return Reading(int(digits), min(score for _, _, score in parts))


def read_clues(grid, groups, *, ink_limit, deadline) -> list[Reading]:
    """Keep one slot per cage, even when a clue cannot be read."""
    gray = np.asarray(grid.convert("L"), dtype=float)
    patches = [clue_patch(gray, group[0], ink_limit) for group in groups]
    line_height = 110
    sheet = Image.new("L", (190, line_height * len(groups)), 255)
    for i, patch in enumerate(patches):
        sheet.paste(patch, (14, i * line_height + 4))

    words = [[] for _ in groups]
    for center, part in _words(sheet, 6, deadline):
        index = center // line_height
        if 0 <= index < len(groups):
            words[index].append(part)

    readings = []
    for group, patch, parts in zip(groups, patches, words):
        batch = _parse(parts, len(group))
        if batch.confidence is not None and batch.confidence >= 60:
            readings.append(batch)
            continue
        # Use the isolated crop's own score, even if its value matches the sheet.
        box = ImageOps.invert(patch).getbbox()
        single = ImageOps.expand(patch.crop(box) if box else patch, border=18, fill=255)
        reading = Reading(None)
        if box or batch.value is not None:
            for mode in (7, 8, 10):
                reading = _parse((part for _, part in _words(single, mode, deadline)), len(group))
                if reading.value is not None:
                    break
        if batch.value is not None and batch.value != reading.value:
            reading = Reading(reading.value, reading.confidence, (batch.value,))
        readings.append(reading)
    return readings


def read_sums(grid, groups, *, ink_limit, deadline):
    """Strict numeric API for callers that require every sum."""
    readings = read_clues(grid, groups, ink_limit=ink_limit, deadline=deadline)
    totals = []
    for group, reading in zip(groups, readings):
        if reading.value is None:
            row, col = divmod(group[0], 9)
            raise ClueError(f"Не прочитал сумму в строке {row+1}, столбце {col+1}.")
        totals.append(reading.value)
    return totals
