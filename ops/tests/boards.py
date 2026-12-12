# SPDX-FileCopyrightText: 2026 yangbobo2021
from .base import BusinessCase


class BoardCase(BusinessCase):
    def add(self, slug, data, code=201, op="new", **kwargs):
        return self.call("post", f"work/{slug}/0/{op}", data, status=code, **kwargs)

    def view(self, item):
        return self.call("get", item["link"].lstrip("/"))

    def extra(self, item):
        return self.view(item)["content"]["extra"]

    def act(self, item, action, data=None, code=200, version=None, **kwargs):
        if version is None:
            version = self.view(item)["version"]
        return self.call(
            "post", item["link"].lstrip("/") + "/" + action, data or {}, code, version, **kwargs
        )

    def form(self, item, action):
        return self.call("get", item["link"].lstrip("/") + "/" + action)
