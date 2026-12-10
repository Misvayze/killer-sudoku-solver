"""Read clue sums in Tesseract TSV coordinates so a missing word cannot shift later sums."""

import csv
import os
import shutil
import subprocess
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


def _tesseract(image, mode, deadline, *, tsv=False):
    executable = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if not executable:
        raise OcrUnavailable("Установи Tesseract с языком eng или укажи путь в TESSERACT_CMD.")
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise PuzzleError("Истекло время распознавания. Пришли более чёткий скриншот.")
    args = [executable, "stdin", "stdout", "-l", "eng", "--psm", str(mode),
            "-c", "tessedit_char_whitelist=0123456789"]
    if tsv:
        args.append("tsv")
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


def read_sums(grid, groups, *, ink_limit, deadline):
    gray = np.asarray(grid.convert("L"), dtype=float)
    patches = [clue_patch(gray, group[0], ink_limit) for group in groups]
    line_height = 110
    sheet = Image.new("L", (190, line_height * len(groups)), 255)
    for i, patch in enumerate(patches):
        sheet.paste(patch, (14, i * line_height + 4))

    words = [[] for _ in groups]
    tsv = _tesseract(sheet, 6, deadline, tsv=True)
    for word in csv.DictReader(tsv.splitlines(), delimiter="\t"):
        if word["level"] == "5" and (word.get("text") or "").isdigit():
            index = (int(word["top"]) + int(word["height"]) // 2) // line_height
            if 0 <= index < len(groups):
                words[index].append((int(word["left"]), word["text"], float(word["conf"])))

    totals = []
    for group, patch, parts in zip(groups, patches, words):
        digits = "".join(text for _, text, _ in sorted(parts))
        confidence = min((score for _, _, score in parts), default=0)
        if confidence < 60 or not _possible(digits, len(group)):
            # A centered crop gives an isolated digit a different reading context.
            box = ImageOps.invert(patch).getbbox()
            single = ImageOps.expand(patch.crop(box) if box else patch, border=18, fill=255)
            for mode in (7, 8, 10):
                digits = _tesseract(single, mode, deadline)
                if _possible(digits, len(group)):
                    break
            else:
                row, col = divmod(group[0], 9)
                raise ClueError(f"Не прочитал сумму в строке {row+1}, столбце {col+1}.")
        totals.append(int(digits))
    return totals
