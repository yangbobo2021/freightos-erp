# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind a proposed destination to the request, without inferring any business action."""

import re
import unicodedata
from functools import cached_property

from ..interaction import directory
from ..interaction.routes import pair

OPEN = r"(?:切换(?:到|至)?|跳转(?:到|至)?|打开|进入|open\s+|switch to\s+|go to\s+)"

# Lexical evidence for a literal menu choice or offline use. No workflow names live here.
START = re.compile(
    r"^(?:(?:能否|可以|麻烦|请|帮我|给我|我要|我想|能不能|please\s+|can you\s+|could you\s+)\s*)*"
    r"(?:"
    + OPEN
    + r"|带我(?:去|到)|前往|转到|去看|调出|切到|跳到|进到|take me to\s+|navigate to\s+|bring up\s+)"
    r"(?:一下|一个|我的(?=页面)|the\s+)?\s*",
    re.I,
)
END = re.compile(r"(?:[。.!！?？]|(?:好吗|可以吗|吧|谢谢|please))+$", re.I)
SUFFIX = re.compile(
    r"(?:的?(?:页面|界面|视图|列表|模块|入口|窗口|功能页)|\s+(?:page|screen|view|list|workspace|module))$",
    re.I,
)


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def target(text):
    if not isinstance(text, str):
        return ""
    text = text.strip()
    if hit := START.match(text):
        return END.sub("", text[hit.end() :]).strip()
    return ""


def name(view, en):
    label = view.label[en]
    return pair(view.context)[en] + " · " + label if view.key.startswith("metric.") else label


def qualified(view, en):
    return pair(view.category)[en] + " · " + name(view, en)


def labels(v):
    zh, en = v.label
    yield zh
    yield en
    # A displayed alternative is also a usable name for a follow-up request.
    yield qualified(v, False)
    yield qualified(v, True)
    if v.ledger:
        yield from pair(v.ledger)
    if v.key.startswith("work."):
        for alias in (*v.label, *v.aliases):
            yield alias + (" workflow" if alias.isascii() else "作业")
    if v.key.startswith("report."):
        yield zh + "报表"
        yield en + " report"
    if v.context:
        cn, english = pair(v.context)
        yield cn + zh
        yield english + " " + en
        if v.key.startswith("metric."):
            yield cn + "报表的" + zh
            yield cn + "的" + zh
            yield cn + zh + "指标"
            yield en + " in " + english
    if v.key.startswith("metric."):
        yield zh + "指标"
        yield en + " metric"
    yield from v.aliases


class Index:
    """One request, one public catalogue. No personal or team names in the model projection."""

    def __init__(self, req):
        self.req = req
        self.views = directory.catalogue(req)

    @cached_property
    def names(self):
        result = {}
        for key, view in self.views.items():
            for value in labels(view):
                if name := normalize(value):
                    result.setdefault(name, set()).add(key)
        return result

    @cached_property
    def titles(self):
        return {
            normalize(label)
            for view in self.views.values()
            if not view.key.startswith("metric.")
            for label in (*view.label, *(pair(view.ledger) if view.ledger else ()))
        }

    def matches(self, phrase):
        # A generated alias must not shadow a visible menu title with a
        # presentation suffix. A title which includes the suffix itself wins.
        full = normalize(phrase)
        base = normalize(SUFFIX.sub("", phrase))
        names = (full, base)
        if base != full and full not in self.titles and base in self.titles:
            names = (base, full)
        for label in names:
            if found := self.names.get(label):
                return {k for k in found if not k.startswith("metric.")} or found
        return set()

    def literal(self, phrase, *, private_only=False):
        standard = self.matches(phrase)
        if standard:
            return [] if private_only else sorted(standard)
        return self.personal(phrase)

    def personal(self, phrase):
        if not phrase:
            return []
        return [
            v.key
            for v in directory.saved(self.req)
            if v.title.casefold() == phrase.strip("《》“”").casefold()
        ]

    def projection(self, en):
        # Only authorised, application-defined names. Neither paths nor record keys
        # nor user-authored content are instruction material.
        result = {}
        for key, v in self.views.items():
            title = v.label[en]
            if v.key.startswith("metric."):
                title = pair(v.context)[en] + " / " + title
            elif v.key.startswith("report."):
                title = ("Report" if en else "报表") + " / " + title
            elif v.key.startswith("work."):
                title = pair(v.context)[en] + " / " + title
            if v.aliases and v.key.startswith("work."):
                title += " / " + next(
                    (alias for alias in v.aliases if alias.isascii() == en), v.label[en]
                )
            if v.requires:
                title += " (requires " + v.requires + ")"
            result["view." + key] = title
        return result

    def model_context(self, en):
        # Keep pages distinct from statistical measures. Report and workflow
        # descriptions come from the same modules that render them. Group the
        # measures once by report so the model still sees the complete catalogue.
        pages = {}
        descriptions = {}
        measures = {}
        for ref, label in self.projection(en).items():
            v = self.views[ref[5:]]
            if v.key.startswith("metric."):
                _, report, metric = v.key.split(".", 2)
                measures.setdefault(report, {})[metric] = v.label[en]
                continue
            pages[ref] = label
            parent = self.views.get(v.section)
            details = []
            if parent and parent != v and not v.key.startswith(("work.", "report.")):
                details.append(parent.label[en])
            if v.purpose:
                details.append(pair(v.purpose)[en])
            other = [a for a in v.aliases if a.isascii() == en and a not in label]
            if other and not v.key.startswith(("rfqs.", "analysis.")):
                details.extend(other[:8])
            if details:
                descriptions[ref] = " · ".join(details)
        return dict(views=pages, view_context=descriptions, measures=measures)

    def active(self, view):
        """Only immutable product keys may leave the server, not raw URLs or filters."""
        path = view.get("route")
        if not path:
            return ""
        pinned = view.get("destination")

        def current(v):
            if v.requires:
                # The public detail page identifies the task, never the selected id.
                return bool(
                    re.fullmatch(re.escape(v.path.split("/:id")[0]) + r"/[1-9]\d*(?:/[^/]+)*", path)
                )
            if path != v.path:
                if v.query or not (
                    v.collection
                    or v.key.startswith("work.")
                    or "/:id" in v.template
                    or v.key == "remittances"
                ):
                    return False
                return bool(re.fullmatch(re.escape(v.path) + r"/[1-9]\d*", path))
            if v.key.startswith("analysis."):
                return v.key == pinned and view.get("kind") == dict(v.query)["kind"]
            return all(str(view.get("filters", {}).get(k, "")) == val for k, val in v.query)

        matches = [v for v in self.views.values() if current(v)]
        if pinned in self.views and self.views[pinned] in matches:
            return "view." + pinned
        if not matches:
            return ""
        return "view." + max(matches, key=lambda v: len(v.query)).key
