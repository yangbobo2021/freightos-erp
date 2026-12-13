# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconciliation should not create arbitrary winners when another optimum exists."""

from itertools import permutations, product

from django.test import SimpleTestCase

from ops.pairing import assign


class ReconciliationChoices(SimpleTestCase):
    def test_all_small_sparse_square_and_rectangular_choices_have_exact_ambiguity_flags(self):
        for height, width in [(2, 3), (3, 3)]:
            for values in product([None, 0, 1], repeat=height * width):
                rows = [
                    {
                        j: v
                        for j, v in enumerate(values[i * width : (i + 1) * width])
                        if v is not None
                    }
                    for i in range(height)
                ]
                exact = []
                for order in permutations(range(width), height):
                    try:
                        score = sum(row[col] for row, col in zip(rows, order, strict=True))
                        exact.append((score, order))
                    except KeyError:
                        continue
                best = assign(rows)
                if not exact:
                    self.assertIsNone(best)
                    continue
                self.assertEqual(best.cost, min(exact)[0])
                self.assertIn((best.cost, best.ids), exact)
                ambiguous = {
                    i
                    for cost, order in exact
                    if cost == best.cost
                    for i in range(height)
                    if order[i] != best.ids[i]
                }
                self.assertEqual(best.ambiguous, ambiguous)
