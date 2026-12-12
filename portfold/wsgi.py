# SPDX-FileCopyrightText: 2026 yangbobo2021
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portfold.settings")
application = get_wsgi_application()
