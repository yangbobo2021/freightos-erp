# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build an actor-specific product directory from the business and action registries.

Only code-owned strings appear in describe(). A record, form data or a historical
message can never add a verb to the directory or supply a link.
"""

from ..boards.base import BOARDS
from ..boards.forms import pair
from ..foundation.fingerprints import digest
from ..semantics.catalogue import SUBJECTS
from ..semantics.procedures import definitions

ROUTES = {
    "concepts": "explore",
    "cargo": "shipments",
    "legs": "shipments",
}
REVIEW = {
    "lead": "由有权主管核对确认|Authorised lead confirmation",
    "independent": "独立复核，不能自审|Independent review with no self-approval",
    "stage": "复核阶段条件并确认|Check stage conditions and confirm",
    "approved": "先核对审批状态再确认|Check approval before confirming",
    "finance": "核对财务权限和凭据后确认|Check finance authority and evidence before confirming",
    "confirm": "人工预览并确认|Review and confirm",
    "board": "按工作台要求核对并确认|Review and confirm on the board",
    "review_required": "预览确认后仍须按流程审批|Subject to the original approval workflow",
}


class Directory:
    def __init__(self, role, commands, paths, links, en=False):
        self.role = role
        self.en = en
        self.commands = {item.code: item for item in commands}
        self.terms = definitions(role)
        self.paths = {}
        for path in paths:
            if not path.command and path.read_term not in self.terms:
                continue
            if path.command and path.command not in self.commands:
                continue
            if path.key in self.paths or path.key in self.terms or path.key.startswith("do."):
                raise ValueError("Ambiguous business capability")
            if path.preview_only and (path.draft or not path.inspect):
                raise ValueError("A preview needs a resolver and cannot record correspondence")
            if (path.draft or path.observation) and not (path.subject and path.inspect):
                raise ValueError("An active capability needs a business object and a resolver")
            self.paths[path.key] = path
        self.links = links

    def next_for(self, key):
        path = self.paths.get(key)
        linked = path.follows if path else self.links.get(key, ())
        return [name for name in linked if name in self.paths]

    def category(self, key):
        if key in self.paths:
            return "path"
        if key in self.terms:
            return "term"
        if key.startswith("do.") and key[3:] in self.commands:
            return "action"
        return ""

    def draft_description(self, key):
        path = self.paths.get(key)
        return pair(path.draft)[self.en] if path and path.draft else ""

    def describe(self):
        """A small, complete index. No language matching takes place here."""
        terms = {}
        for k, term in self.terms.items():
            terms[k] = [pair(term.title)[self.en], pair(term.meaning)[self.en]]
            if links := self.next_for(k):
                terms[k].append(links)
        paths = {}
        records = {}
        for k, path in self.paths.items():
            info = path.describe(self.en)
            paths[k] = [info["title"], " → ".join(info["route"]), info["condition"], info["effect"]]
            if path.inspect and path.subject:
                records.setdefault(path.subject, []).append(k)
        actions = {}
        for cmd in self.commands.values():
            group = actions.setdefault(cmd.kind, {})
            if cmd.board and not group:
                group["_"] = pair(BOARDS[cmd.kind].title)[self.en]
            group[cmd.verb] = pair(cmd.title)[self.en]
        return dict(
            paths=paths,
            terms=terms,
            actions=actions,
            record_paths=records,
            editable_documents={
                p.key: self.draft_description(p.key) for p in self.paths.values() if p.draft
            },
            observations={p.key: p.observation for p in self.paths.values() if p.observation},
        )

    def card(self, key):
        category = self.category(key)
        if not category:
            return None
        if category == "term":
            obj = self.terms[key].public(self.role)
            data = {k: v[self.en] if isinstance(v, list) else v for k, v in obj.items()}
            if data["restricted"]:
                data["step"] = pair(
                    "当前岗位只可查看说明。|Your role may read this guidance only."
                )[self.en]
        elif category == "path":
            path = self.paths[key]
            data = dict(
                **path.describe(self.en),
                to=path.to,
                command=path.command,
                subject=path.subject,
                requires_receipt=path.requires_receipt,
            )
        else:
            cmd = self.commands[key[3:]]
            title = pair(cmd.title)[self.en]
            target = ROUTES.get(cmd.kind, cmd.kind)
            caption = target
            if cmd.board:
                caption = pair(BOARDS[cmd.kind].title)[self.en]
                target = "work/" + target
            elif target in SUBJECTS:
                caption = pair(SUBJECTS[target].title)[self.en]
            else:
                caption = pair(
                    {
                        "rates": "运价|Rates",
                        "rfqs": "客户询价|Enquiries",
                        "explore": "探索|Explore",
                        "payables": "供应商对账|Supplier reconciliation",
                    }.get(target, target)
                )[self.en]
            data = dict(
                title=title,
                condition=pair(cmd.condition)[self.en],
                command=cmd.code,
                effect=pair(REVIEW[cmd.approval])[self.en],
                to="/" + target,
                route=[caption, title],
                subject=cmd.kind,
                target=not cmd.creates,
                entry_only=True,
            )
        data.update(key=key, category=category, follows=self.next_for(key))
        data["revision"] = digest(data)[:16]
        return data
