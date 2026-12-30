import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageOps

from killer_sudoku import OcrUnavailable, PuzzleError, solve_image
from killer_sudoku.ocr import read_sums
from killer_sudoku.vision import CELL, SIDE, check_empty_cells, extract_grid, load_image

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def as_file(image, fmt="PNG", **options):
    buf = BytesIO()
    image.save(buf, fmt, **options)
    buf.seek(0)
    return buf


class ImageTests(unittest.TestCase):
    def assert_golden(self, source, name="screenshot"):
        expected = json.loads((EXAMPLES / (name + ".json")).read_text())
        result = solve_image(source)
        self.assertEqual(result.as_dict(), expected)
        self.assertEqual(result.image.size, (SIDE, SIDE))

    def test_original_board(self):
        self.assert_golden(EXAMPLES / "screenshot.png")

    def test_independent_transparent_board(self):
        self.assert_golden(EXAMPLES / "transparent.png", "transparent")

    def test_quarter_turns(self):
        for name in ("screenshot", "transparent"):
            board = load_image(EXAMPLES / (name + ".png"))
            for angle in (90, 180, 270):
                with self.subTest(name=name, angle=angle):
                    self.assert_golden(as_file(board.rotate(angle, expand=True)), name)

    def test_dark_board_with_light_clues(self):
        board = load_image(EXAMPLES / "screenshot.png")
        dark = ImageOps.invert(board).point([25 + round(i * 0.78) for i in range(256)] * 3)
        self.assert_golden(as_file(dark.rotate(90, expand=True)))

    def test_dark_margins_around_light_board(self):
        board = load_image(EXAMPLES / "transparent.png")
        self.assert_golden(as_file(ImageOps.expand(board, 160, "#161616")), "transparent")

    def test_shadow_with_rotation(self):
        for name in ("screenshot", "transparent"):
            board = load_image(EXAMPLES / (name + ".png"))
            gradient = Image.linear_gradient("L").rotate(90).resize(board.size)
            shade = gradient.point(lambda value: 128 + value / 2).convert("RGB")
            shaded = ImageChops.multiply(board, shade)
            for angle in (0, 3):
                with self.subTest(name=name, angle=angle):
                    photo = shaded.rotate(angle, Image.Resampling.BICUBIC,
                                          expand=True, fillcolor="white")
                    self.assert_golden(as_file(photo, "JPEG", quality=85), name)

    def test_rotated_boards(self):
        for name in ("screenshot", "transparent"):
            board = load_image(EXAMPLES / (name + ".png"))
            for angle in (-3, 1, 3):
                with self.subTest(name=name, angle=angle):
                    rotated = board.rotate(angle, Image.Resampling.BICUBIC,
                                           expand=True, fillcolor="white")
                    self.assert_golden(as_file(rotated), name)

    def test_perspective_boards(self):
        for name in ("screenshot", "transparent"):
            with self.subTest(name=name):
                board = load_image(EXAMPLES / (name + ".png"))
                tilted = board.transform(
                    board.size, Image.Transform.PERSPECTIVE,
                    (1.13, 0.06, -99, -0.04, 1.18, -28, 0, 0.00009),
                    Image.Resampling.BICUBIC, fillcolor="white",
                )
                self.assert_golden(as_file(tilted), name)

    def test_transparent_board_on_white(self):
        self.assert_golden(as_file(load_image(EXAMPLES / "transparent.png")), "transparent")

    def test_grayscale(self):
        gray = load_image(EXAMPLES / "screenshot.png").convert("L")
        self.assert_golden(as_file(gray))

    def test_lower_resolution(self):
        board = load_image(EXAMPLES / "screenshot.png")
        self.assert_golden(as_file(board.resize((810, 819), Image.Resampling.LANCZOS)))

    def test_jpeg_compression(self):
        board = load_image(EXAMPLES / "screenshot.png")
        self.assert_golden(as_file(board, "JPEG", quality=75))

    def test_header_and_margins(self):
        board = load_image(EXAMPLES / "screenshot.png")
        image = ImageOps.expand(board, (90, 180, 70, 60), fill="white")
        ImageDraw.Draw(image).text((100, 70), "Expert     00:01", fill="black")
        self.assert_golden(as_file(image))

    def test_bad_image(self):
        with self.assertRaisesRegex(PuzzleError, "прочитать"):
            solve_image(BytesIO(b"not an image"))

    def test_blank_image(self):
        with self.assertRaisesRegex(PuzzleError, "сетку"):
            solve_image(as_file(Image.new("RGB", (200, 200), "white")))

    def test_pixel_limit(self):
        with patch("killer_sudoku.vision.MAX_PIXELS", 10), self.assertRaisesRegex(PuzzleError, "Мп"):
            load_image(as_file(Image.new("RGB", (4, 4))))

    def test_given_in_center(self):
        grid = extract_grid(load_image(EXAMPLES / "screenshot.png"))
        ImageDraw.Draw(grid).rectangle((CELL//2, 40, CELL//2 + 7, 75), fill="black")
        with self.assertRaisesRegex(PuzzleError, "отметка"):
            check_empty_cells(grid)

    def test_missing_tesseract(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, TESSERACT_CMD=str(Path(tmp) / "absent")):
                with self.assertRaises(OcrUnavailable):
                    solve_image(EXAMPLES / "screenshot.png")

    def test_missing_ocr_word_preserves_the_following_group(self):
        # Line 2 is absent. The word from line 3 must stay with the third cage.
        tsv = ("level\tleft\ttop\theight\tconf\ttext\n"
               "5\t5\t5\t12\t95\t9\n5\t5\t225\t12\t95\t8")
        grid = Image.new("L", (SIDE, SIDE), 255)
        ImageDraw.Draw(grid).rectangle((CELL + 16, 10, CELL + 24, 27), fill=0)
        isolated = "level\tleft\ttop\theight\tconf\ttext\n5\t5\t5\t12\t94\t4"
        with patch("killer_sudoku.ocr._tesseract", side_effect=[tsv, isolated]):
            totals = read_sums(grid, [[0], [1], [2]], ink_limit=95, deadline=monotonic()+10)
        self.assertEqual(totals, [9, 4, 8])
