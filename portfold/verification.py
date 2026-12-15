# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Independent suites for the default deployment and optional operating businesses."""

import os
from contextlib import contextmanager
from unittest.mock import patch

from django.conf import settings
from django.core.management.base import CommandError
from django.test.runner import DiscoverRunner


def reject_grant(sender, instance, **_):
    if instance.extensions or instance.retained_extensions:
        raise RuntimeError("Forwarding-only verification cannot grant or retain operator modules.")


@contextmanager
def forwarding_only():
    from django.db.models.signals import pre_save
    from django.test import modify_settings

    from ops.models import Workspace

    marker = object()
    pre_save.connect(reject_grant, sender=Workspace, weak=False, dispatch_uid=marker)
    try:
        with modify_settings(MIDDLEWARE={"prepend": "portfold.forwarding_checks.check_requests"}):
            yield
    finally:
        pre_save.disconnect(sender=Workspace, dispatch_uid=marker)


def no_provider(*args, **kwargs):
    raise AssertionError("Unexpected external model request in the test suite.")


class ProductRunner(DiscoverRunner):
    @classmethod
    def add_arguments(cls, parser):
        super().add_arguments(parser)
        parser.add_argument(
            "--product",
            choices=("base", "operator", "all"),
            default="all",
            help="Only run scenarios for the selected product profile.",
        )

    def __init__(self, *args, product="all", **kw):
        if settings.PRODUCTION or settings.SANDBOX:
            raise CommandError("Run tests in a dedicated test environment.")
        super().__init__(*args, **kw)
        self.product = product
        if product == "base":
            self.exclude_tags.add("operator")
        elif product == "operator":
            if self.tags or "operator" in self.exclude_tags:
                raise CommandError("Do not mix product selection with incompatible test tags.")
            self.tags.add("operator")
        elif product != "all":
            raise CommandError("Unknown product verification profile.")

    def build_suite(self, test_labels=None, **kwargs):
        suite = super().build_suite(test_labels, **kwargs)
        if self.product != "all" and not suite.countTestCases():
            raise CommandError("No scenarios matched the selected product profile.")
        return suite

    def observing(self):
        return self.product == "base" and bool(os.environ.get("PORTFOLD_CHECK_REVISION"))

    def get_resultclass(self):
        if self.observing():
            from scripts.run_evidence import Events

            return Events
        return super().get_resultclass()

    @patch("ops.assistant.httpx.post", new=no_provider)
    def run_suite(self, suite, **kwargs):
        if self.product == "base":
            with forwarding_only():
                result = super().run_suite(suite, **kwargs)
                if self.observing():
                    from django.db import connection

                    result.save(connection.vendor)
                return result
        return super().run_suite(suite, **kwargs)
