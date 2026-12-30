import json
import unittest
from pathlib import Path
from unittest.mock import patch

from killer_sudoku import PuzzleError, solve_image
from killer_sudoku.ocr import Reading
from killer_sudoku.pipeline import ReviewRequired

SOURCE = Path(__file__).resolve().parents[1] / "examples" / "screenshot.png"


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.expected = json.loads(SOURCE.with_suffix(".json").read_text())
        self.clues = [Reading(c["sum"], 96) for c in self.expected["cages"]]

    def test_compensating_errors_trigger_a_second_pass(self):
        wrong = self.clues.copy()
        wrong[:2] = [Reading(8, 88), Reading(13, 66)]
        self.assertEqual(sum(r.value for r in wrong), 405)
        with patch("killer_sudoku.pipeline.read_clues", side_effect=[wrong, self.clues]) as read:
            self.assertEqual(solve_image(SOURCE).as_dict(), self.expected)
            self.assertEqual(read.call_count, 2)

    def test_combine_incomplete_passes(self):
        passes = []
        for index in range(3):
            clues = self.clues.copy()
            clues[index] = Reading(None)
            passes.append(clues)
        with patch("killer_sudoku.pipeline.read_clues", side_effect=passes):
            self.assertEqual(solve_image(SOURCE).as_dict(), self.expected)

    def test_conflict_precedes_consistent_clue_and_preserves_alternatives(self):
        passes = []
        for value in (13, 14, 13):
            clues = self.clues.copy()
            clues[0] = Reading(9, 5)
            clues[1] = Reading(value, 73)
            passes.append(clues)
        with patch("killer_sudoku.pipeline.read_clues", side_effect=passes):
            with self.assertRaises(ReviewRequired) as caught:
                solve_image(SOURCE)
        prompt = caught.exception
        self.assertEqual(prompt.index, 1)
        self.assertEqual(prompt.review.readings[1], Reading(13, 73, (14,)))
        self.assertEqual(prompt.review.correct(1, 12).as_dict(), self.expected)

    def test_missing_value_requires_confirmation_even_when_405_implies_it(self):
        self.clues[0] = Reading(None)
        with patch("killer_sudoku.pipeline.read_clues", return_value=self.clues):
            with self.assertRaises(ReviewRequired) as caught:
                solve_image(SOURCE)
        self.assertEqual(caught.exception.index, 0)
        self.assertIsNone(caught.exception.review.readings[0].value)

    def test_timeout_does_not_trigger_more_ocr(self):
        with patch("killer_sudoku.pipeline.read_clues", return_value=self.clues) as read:
            with patch("killer_sudoku.pipeline.solve", side_effect=PuzzleError("timeout")):
                with self.assertRaisesRegex(PuzzleError, "timeout"):
                    solve_image(SOURCE)
        self.assertEqual(read.call_count, 1)

    def test_many_unreadable_clues_request_a_new_image(self):
        clues = [Reading(None)] * len(self.clues)
        with patch("killer_sudoku.pipeline.read_clues", return_value=clues):
            with self.assertRaisesRegex(PuzzleError, "чёткое фото"):
                solve_image(SOURCE)

    def test_rank_observed_alternative_by_sum_gap(self):
        self.clues[0] = Reading(9, 20, (8,))
        self.clues[1] = Reading(14, 75, (12, 17))
        with patch("killer_sudoku.pipeline.read_clues", return_value=self.clues):
            with self.assertRaises(ReviewRequired) as caught:
                solve_image(SOURCE)
        self.assertEqual(caught.exception.index, 1)
        self.assertEqual(caught.exception.review.correct(1, 12).as_dict(), self.expected)
