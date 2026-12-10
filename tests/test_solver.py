import json
import unittest
from pathlib import Path

from killer_sudoku import PuzzleError, solve
from killer_sudoku.solver import ROWS, validate_cages

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class SolverTests(unittest.TestCase):
    def setUp(self):
        fixture = json.loads((EXAMPLES / "screenshot.json").read_text())
        self.groups = [g["cells"] for g in fixture["cages"]]
        self.totals = [g["sum"] for g in fixture["cages"]]
        self.values = sum(fixture["grid"], [])

    def test_golden_puzzle(self):
        self.assertEqual(solve(self.groups, self.totals), self.values)

    def test_missing_sum_is_not_silently_dropped(self):
        self.totals[1] = None
        with self.assertRaisesRegex(PuzzleError, "группе 2"):
            solve(self.groups, self.totals)

    def test_mismatched_number_of_sums(self):
        with self.assertRaises(PuzzleError):
            solve(self.groups, self.totals[:-1])

    def test_overlap(self):
        self.groups[1].append(self.groups[0][0])
        with self.assertRaises(PuzzleError):
            validate_cages(self.groups, self.totals)

    def test_uncovered_cell(self):
        self.groups[1].pop()
        with self.assertRaises(PuzzleError):
            validate_cages(self.groups, self.totals)

    def test_out_of_bounds_cell(self):
        self.groups[0] = [81]
        with self.assertRaises(PuzzleError):
            validate_cages(self.groups, self.totals)

    def test_disconnected_cage(self):
        self.groups[0][0], self.groups[1][1] = self.groups[1][1], self.groups[0][0]
        with self.assertRaisesRegex(PuzzleError, "сторонами"):
            validate_cages(self.groups, self.totals)

    def test_impossible_sum_for_size(self):
        self.totals[0] = 12
        with self.assertRaisesRegex(PuzzleError, "невозможна"):
            validate_cages(self.groups, self.totals)

    def test_global_sum(self):
        self.totals[1] += 1
        with self.assertRaisesRegex(PuzzleError, "405"):
            validate_cages(self.groups, self.totals)

    def test_correct_total_can_still_be_unsatisfiable(self):
        totals = self.values.copy()
        totals[0], totals[9] = totals[9], totals[0]
        with self.assertRaisesRegex(PuzzleError, "решения нет"):
            solve([[p] for p in range(81)], totals)

    def test_duplicate_within_cage_beyond_sudoku_peers(self):
        # Cells 4 and 9 both contain 1. They share no row, column or box.
        cage = [0, 9, 10, 11, 12, 3, 4]
        groups = [cage] + [[p] for p in range(81) if p not in cage]
        totals = [sum(self.values[p] for p in group) for group in groups]
        with self.assertRaisesRegex(PuzzleError, "решения нет"):
            solve(groups, totals)

    def test_ambiguous_partition(self):
        with self.assertRaisesRegex(PuzzleError, "несколько"):
            solve(ROWS, [45] * 9)

    def test_timeout_distinct_from_no_solution(self):
        with self.assertRaisesRegex(PuzzleError, "время"):
            solve(self.groups, self.totals, seconds=0)
