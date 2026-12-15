# SPDX-FileCopyrightText: 2026 yangbobo2021
"""List live house costs for one supplier line without treating a master as a job."""

from collections import Counter, defaultdict

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..charge_sources import origin, with_sources
from ..foundation.fingerprints import digest
from ..models import Charge, Consol, Shipment, Stage
from ..money import formatted
from .match import canonical, history, normalize


def lookup(ws, ref):
    exact = Consol.objects.filter(workspace=ws).filter(Q(number__iexact=ref) | Q(mbl__iexact=ref))
    groups = list(exact[:2])
    if len(groups) != 1:
        raise ValidationError("请填写本机构唯一的集运编号或主单号。")
    return groups[0]


def population(ws, group=None, *, groups=None):
    return (
        Shipment.objects.filter(workspace=ws, consol__in=groups if groups is not None else [group])
        .exclude(stage=Stage.CANCELLED)
        .only("number", "version", "hbl", "customer_name", "weight", "volume", "packages", "stage")
        .order_by("pk")
    )


def prior(sources):
    """Count each approved source at most once per observed basis and matched cost."""
    observed = defaultdict(Counter)
    labels = defaultdict(Counter)
    for doc, assignments in sources.iterator(chunk_size=5):
        votes = defaultdict(set)
        choices = defaultdict(set)
        for source, link in zip(doc["lines"], assignments, strict=True):
            if a := link.get("allocation"):
                k = (a["group"]["mode"], normalize(source["item"]))
                votes[k].add(a["basis"])
                choices[k].update(normalize(p["item"]) for p in a["parts"])
        for k, values in votes.items():
            observed[k].update(sorted(values))
            labels[k].update(sorted(choices[k]))
    return {k: agreement(v, labels[k]) for k, v in observed.items()}


def agreement(observed, labels):
    agreed = len(observed) == 1 and sum(observed.values()) >= 2
    basis = next(iter(observed)) if agreed else ""
    label = next(iter(labels)) if len(labels) == 1 and sum(labels.values()) >= 2 else ""
    return dict(counts=dict(observed), basis=basis if basis != "manual" else "", item=label)


def overview(group):
    return dict(
        id=group.pk,
        number=group.number,
        master=group.mbl,
        mode=group.mode,
        origin=group.origin,
        destination=group.destination,
    )


def measures(job):
    return dict(
        weight=str(job.weight) if job.weight is not None else "",
        volume=str(job.volume) if job.volume is not None else "",
        pieces=job.packages,
    )


class Pool:
    """One cached view per distinct consolidation during a combined submission."""

    def __init__(self, req, packet, doc):
        self.req = req
        self.ws = req.workspace
        self.packet = packet
        self.doc = doc
        self.groups = {}
        self.histories = None
        self.evidence = (
            history(self.ws)
            .filter(bill__party=doc["vendor"], bill__currency=doc["currency"])
            .values_list("checked", "assignments")[:200]
        )

    def context(self, src):
        if src not in self.groups:
            g = lookup(self.ws, src)
            jobs = list(population(self.ws, g)[:301])
            if not 2 <= len(jobs) <= 300:
                raise ValidationError("分摊需同一集运内 2 至 300 票未取消业务。")
            charges = with_sources(
                Charge.objects.filter(
                    workspace=self.ws,
                    shipment__in=jobs,
                    party=self.doc["vendor"],
                    currency=self.doc["currency"],
                    direction="AP",
                    pass_through=False,
                    state="estimated",
                ).order_by("pk"),
                self.ws,
            )
            records = list(charges[:1501])
            if len(records) > 1500:
                raise ValidationError("同一集运的供应商预估超过 1500 笔，请分开核对。")
            offers = defaultdict(list)
            busy = Counter()
            for c in records:
                if c.shipment.stage in Stage.concluded() or origin(c):
                    busy[c.shipment_id] += 1
                else:
                    offers[c.shipment_id].append(
                        dict(
                            id=c.pk,
                            number=c.number,
                            version=c.version,
                            item=c.item,
                            party_id=(c.directory.get("party") or {}).get("id"),
                            estimate=formatted(c.amount, c.currency),
                        )
                    )
            self.groups[src] = (g, jobs, offers, busy)
        return self.groups[src]

    def details(self, index, src):
        if not 1 <= index <= len(self.doc["lines"]):
            raise ValidationError("请核对原单行号。")
        line = self.doc["lines"][index - 1]
        group, jobs, offers, busy = self.context(src)
        label = normalize(line["item"])
        pair = (group.mode, label)
        if self.histories is None:
            self.histories = prior(self.evidence)
        stats = self.histories.get(pair, dict(counts={}, basis="", item=""))
        ref = canonical(line["ref"])
        anchor = (
            "unreferenced"
            if not ref
            else "master"
            if ref in (canonical(group.number), canonical(group.mbl))
            else "different"
        )
        rows = []
        for j in jobs:
            options = offers[j.pk]
            names = [c for c in options if normalize(c["item"]) == label]
            learned = [
                c for c in options if stats["item"] and normalize(c["item"]) == stats["item"]
            ]
            suggested = None
            if not options:
                status = (
                    "closed"
                    if j.stage in Stage.concluded()
                    else "held"
                    if busy[j.pk]
                    else "missing"
                )
            elif not (names or learned):
                status = "choose"
            elif len({c["id"] for c in [*names, *learned]}) != 1:
                status = "conflict"
            else:
                status = "exact" if names else "history"
                suggested = (names or learned)[0]["id"]
            rows.append(
                dict(
                    id=j.pk,
                    number=j.number,
                    house=j.hbl,
                    version=j.version,
                    customer=j.customer_name,
                    measures=measures(j),
                    options=options,
                    held=busy[j.pk],
                    reason=status,
                    suggested=suggested,
                )
            )
        scope = dict(
            group=overview(group),
            group_version=group.version,
            anchor=anchor,
            line=index,
            reference=self.doc["reference"],
            currency=self.doc["currency"],
            source=line,
            jobs=rows,
            history=stats,
        )
        actor = self.req.member
        basis = (
            self.ws.pk,
            actor.pk,
            actor.version,
            actor.role,
            self.packet.pk,
            self.packet.version,
            self.packet.checksum,
            self.doc,
            scope,
        )
        return dict(scope, snapshot=digest(basis))

    def current(self, index, selection):
        scope = self.details(index, selection["consol"])
        if scope["snapshot"] != selection["snapshot"]:
            raise Conflict("集运、费用或分摊依据已变化，请重新匹配。")
        return scope
