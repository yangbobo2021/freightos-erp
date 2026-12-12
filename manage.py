#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
import sys

from django.core.management import execute_from_command_line

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portfold.settings")
    execute_from_command_line(sys.argv)
