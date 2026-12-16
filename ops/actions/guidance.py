# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A business module declares the steps its own UI exposes, independently of chat."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Path:
    key: str
    title: str
    to: str
    path: tuple[str, ...]
    condition: str
    effect: str
    command: str
    subject: str = ""
    anchor: str = ""
    follows: tuple[str, ...] = ()
    # Only a module resolver can add a current record, a blocker or an editable document.
    inspect: object = None
    reference: str = ""
    read_term: str = ""

    def describe(self, en):
        return dict(
            title=self.title.split("|")[en],
            route=[step.split("|")[en] for step in self.path],
            condition=self.condition.split("|")[en],
            effect=self.effect.split("|")[en],
        )
