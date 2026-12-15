# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Signals cover individual saves. These hooks cover set-based writes as well."""

from contextvars import ContextVar

from django.db import models

active_write = ContextVar("active_write", default=None)


class TrackedRows(models.QuerySet):
    def update(self, **kwargs):
        journal = active_write.get()
        if journal and journal.tracks(self.model):
            for obj in self.iterator(chunk_size=200):
                journal.previous(obj)
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        journal = active_write.get()
        if not journal or not journal.tracks(self.model):
            return super().bulk_create(objs, *args, **kwargs)
        if kwargs.get("update_conflicts") or kwargs.get("ignore_conflicts"):
            raise ValueError("Use explicit versions for tracked updates.")
        rows = super().bulk_create(objs, *args, **kwargs)
        for row in rows:
            journal.inserted(row)
        return rows
