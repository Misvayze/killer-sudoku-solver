"""Validate a 9×9 partition, propagate domains and prove uniqueness by search."""

from collections import Counter, defaultdict
from itertools import combinations
from time import monotonic

from .errors import ClueError, NoSolution, PuzzleError

DIGITS = frozenset(range(1, 10))
ROWS = tuple(tuple(range(9 * r, 9 * r + 9)) for r in range(9))
COLS = tuple(tuple(range(c, 81, 9)) for c in range(9))
BOXES = tuple(tuple(9 * (r + dr) + c + dc for dr in range(3) for dc in range(3))
              for r in (0, 3, 6) for c in (0, 3, 6))
UNITS = ROWS + COLS + BOXES

COMBINATIONS = defaultdict(list)
for size in range(1, 10):
    for combo in combinations(range(1, 10), size):
        COMBINATIONS[size, sum(combo)].append(frozenset(combo))


def _connected(group):
    seen = {group[0]}
    stack = [group[0]]
    while stack:
        r, c = divmod(stack.pop(), 9)
        for cell in group:
            nr, nc = divmod(cell, 9)
            if cell not in seen and abs(r - nr) + abs(c - nc) == 1:
                seen.add(cell)
                stack.append(cell)
    return len(seen) == len(group)


def validate_cages(groups, totals):
    if len(groups) != len(totals):
        raise ClueError("Количество сумм и групп различается.")
    cells = Counter(cell for group in groups for cell in group)
    if cells != Counter(range(81)) or any(type(p) is not int for p in cells):
        raise PuzzleError("Каждая из 81 клеток должна принадлежать ровно одной группе.")
    for index, (group, total) in enumerate(zip(groups, totals), start=1):
        if type(total) is not int or (len(group), total) not in COMBINATIONS:
            raise ClueError(f"Пропущена или невозможна сумма в группе {index}.")
        if not _connected(group):
            raise PuzzleError(f"Клетки группы {index} должны соприкасаться сторонами.")
    if sum(totals) != 405:
        raise ClueError(f"Сумма подсказок равна {sum(totals)}. Ожидалось 405.")


def valid_solution(values, groups, totals):
    if len(values) != 81:
        return False
    for unit in UNITS:
        if {values[p] for p in unit} != DIGITS:
            return False
    for group, total in zip(groups, totals):
        digits = [values[p] for p in group]
        if len(set(digits)) != len(group) or sum(digits) != total:
            return False
    return True


def _propagate(domains, all_units, cages, deadline):
    while True:
        if monotonic() >= deadline:
            raise PuzzleError("Истекло время проверки единственности решения.")
        before = sum(map(len, domains))
        for unit in all_units:
            fixed = [next(iter(domains[p])) for p in unit if len(domains[p]) == 1]
            if len(set(fixed)) != len(fixed):
                return False
            for p in unit:
                if len(domains[p]) > 1:
                    domains[p].difference_update(fixed)

        for group, total in cages:
            available = set().union(*(domains[p] for p in group))
            fixed = set().union(*(domains[p] for p in group if len(domains[p]) == 1))
            possible = [combo for combo in COMBINATIONS[len(group), total]
                        if fixed <= combo <= available and all(domains[p] & combo for p in group)]
            if not possible:
                return False
            allowed = set().union(*possible)
            for p in group:
                domains[p].intersection_update(allowed)

        if any(not domain for domain in domains):
            return False
        for unit in UNITS:
            for digit in DIGITS:
                positions = [p for p in unit if digit in domains[p]]
                if not positions:
                    return False
                if len(positions) == 1:
                    domains[positions[0]] = {digit}
        if sum(map(len, domains)) == before:
            return True


def solve(groups, totals, *, seconds=20):
    """Return 81 row-major digits only after establishing a unique solution."""
    validate_cages(groups, totals)
    all_units = UNITS + tuple(groups)
    cages = tuple(zip(groups, totals))
    deadline = monotonic() + seconds
    answers = []

    def search(domains):
        if not _propagate(domains, all_units, cages, deadline):
            return
        open_cells = [p for p, domain in enumerate(domains) if len(domain) > 1]
        if not open_cells:
            values = [next(iter(domain)) for domain in domains]
            if valid_solution(values, groups, totals):
                answers.append(values)
            return
        cell = min(open_cells, key=lambda p: len(domains[p]))
        for value in sorted(domains[cell]):
            child = [domain.copy() for domain in domains]
            child[cell] = {value}
            search(child)
            if len(answers) >= 2:
                return

    search([set(DIGITS) for _ in range(81)])
    if not answers:
        raise NoSolution("По распознанным условиям решения нет.")
    if len(answers) > 1:
        raise PuzzleError("По распознанным условиям есть несколько решений.")
    return answers[0]
