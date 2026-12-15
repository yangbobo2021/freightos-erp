# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind the approved IR-003 checklist to named tests in the core product only."""

import re
from collections import defaultdict

from scripts.reference_scope import BASE, ROOT, read_csv

INTENT = ROOT / "specs/intents/003-native-forwarding.md"
CASES = BASE / "native.csv"


def bindings(backend, browser, *, cases=CASES, intent=INTENT):
    labels = re.findall(
        r"^- \[[ x]\] (\d\d) (P[012] .+)$", intent.read_text(encoding="utf-8"), re.M
    )
    if [number for number, _ in labels] != [f"{n:02}" for n in range(1, 15)]:
        raise ValueError("IR-003: incomplete or repeated checklist")
    items = {"N" + number: title for number, title in labels}
    refs = defaultdict(set)
    seen = set()
    for row in read_csv(cases):
        test = row.get("test")
        keys = (row.get("items") or "").split()
        if not keys or sorted(set(keys)) != keys or not items.keys() >= set(keys):
            raise ValueError(f"IR-003: invalid items for {test}")
        if test in seen or (test not in backend and test not in browser):
            raise ValueError(f"IR-003: duplicate or missing basic scenario {test}")
        seen.add(test)
        for key in keys:
            refs[key].add(test)
    for key in items:
        if not refs[key] & backend or (key != "N01" and not refs[key] & browser):
            raise ValueError(f"IR-003: missing surface for {key}")
    for mode in ("air", "ocean"):
        for direction in ("export", "import"):
            prefix = f"ops/tests/test_native_{mode}.py::{mode.title()}Journeys.test_"
            web = f"web/tests/native.spec.ts::{mode} {direction} follows one instruction"
            if prefix + mode + "_" + direction not in refs["N14"] or not any(
                key.startswith(web) for key in refs["N14"]
            ):
                raise ValueError(f"IR-003: missing journey {mode} {direction}")
    return (
        [dict(id=key, goal=title) for key, title in items.items()],
        [dict(id=key, test=test) for key, tests in refs.items() for test in sorted(tests)],
    )
