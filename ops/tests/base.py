# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.contrib.auth.models import User
from django.core.cache import caches
from django.core.cache.backends.locmem import LocMemCache
from django.test import TestCase
from rest_framework.test import APIClient

from ops.accounts import initialize
from ops.models import Membership


class BusinessCase(TestCase):
    extensions = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.extensions:
            cls.tags = {*getattr(cls, "tags", ()), "operator"}

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("kira", password="Globe-Test-case77")
        cls.workspace = initialize("North", cls.owner)
        cls.remote = initialize("South", cls.owner)
        if cls.extensions:
            from ops.product import validate

            for company in (cls.workspace, cls.remote):
                company.extensions = validate(cls.extensions)
                company.save(update_fields=["extensions"])

    def setUp(self):
        # TestCase rolls back the user sequence, not DRF's per-user counters.
        # Keep the production throttle intact within each independent scenario.
        local_cache = caches["default"]
        if isinstance(local_cache, LocMemCache):
            local_cache.clear()
        self.client = APIClient()
        self.use(self.owner, self.workspace)

    def use(self, user, workspace):
        self.client.force_login(user)
        self.client.credentials(HTTP_X_WORKSPACE=str(workspace.pk))

    def member(self, role, username=None):
        user = User.objects.create_user(username or "member_" + role)
        Membership.objects.create(workspace=self.workspace, user=user, role=role)
        return user

    def call(self, method, path, data=None, status=200, version=None, **extra):
        if version is not None:
            extra["HTTP_IF_MATCH"] = str(version)
        result = getattr(self.client, method)("/api/" + path + "/", data, **extra)
        self.assertEqual(result.status_code, status, getattr(result, "data", result.status_code))
        return result.json()

    def create(self, path, data, **kwargs):
        return self.call("post", path, data, status=201, **kwargs)
