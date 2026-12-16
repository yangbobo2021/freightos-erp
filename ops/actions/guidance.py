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
    # Distinguish an editable correspondence draft from its eventual command.
    draft: str = ""
    # The business projection behind this feature when actual values are requested.
    observation: str = ""
    # A command can gate an earlier, non-committing step (e.g. form prefill).
    # New operations are authoritative by default, even without a resolver.
    preview_only: bool = False

    @property
    def requires_receipt(self):
        return bool(self.draft or (self.command and not self.preview_only))

    def describe(self, en):
        return dict(
            title=self.title.split("|")[en],
            route=[step.split("|")[en] for step in self.path],
            condition=self.condition.split("|")[en],
            effect=self.effect.split("|")[en],
        )
