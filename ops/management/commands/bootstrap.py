# SPDX-FileCopyrightText: 2026 yangbobo2021
import getpass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import ValidationError

from ops.accounts import account, initialize
from ops.continuity.gate import require_active
from ops.models import LoginAttempt, Workspace


class Command(BaseCommand):
    help = "Create the first organization and its administrator via an interactive prompt."

    def add_arguments(self, parser):
        parser.add_argument(
            "--training",
            action="store_true",
            help="Create a separate workspace populated with fictional cases.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        require_active()
        LoginAttempt.objects.select_for_update().get_or_create(key="initialization")
        if Workspace.objects.exists():
            raise CommandError("Already initialized")
        company = input("Organization: ").strip()
        if not 1 <= len(company) <= 100:
            raise CommandError("Invalid organization name")
        try:
            user = account(
                {
                    "username": input("Login: "),
                    "name": input("Display name: "),
                    "password": getpass.getpass("Password: "),
                }
            )
        except ValidationError as error:
            raise CommandError(str(error.detail)) from error
        initialize(company, user)
        if options["training"]:
            from ops.training import populate

            populate(initialize("港序 · 培训空间", user, training=True), user)
        self.stdout.write(self.style.SUCCESS("Workspace ready"))
