# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review candidate identities locally. A hit is a reason to compare, never a silent merge."""

from dataclasses import dataclass
from heapq import nlargest

from django.db.models import Q
from django.utils import timezone
from rapidfuzz.fuzz import ratio
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise, scoped
from ..air.models import AirCredential
from ..billing.models import FundsOrder
from ..dwell.models import Assessment
from ..models import Charge, Customer, Enquiry, Quote, Stage
from ..records import text_input
from .models import NameDecision
from .validation import Identifiers, compact, international, normalized

FIELDS = (
    "name",
    "local_name",
    "aliases",
    "country",
    "registration",
    "phone",
    "phone_country",
    "international",
    "email",
    "address",
)
SUFFIXES = (
    "corporation",
    "incorporated",
    "companylimited",
    "limited",
    "gmbh",
    "coltd",
    "ltd",
    "llc",
    "corp",
    "inc",
    "股份有限公司",
    "有限责任公司",
    "有限公司",
)


def facts(org):
    return {k: getattr(org, k) for k in FIELDS}


def card(org):
    return dict(
        id=org.pk,
        number=org.number,
        version=org.version,
        name=org.name,
        local_name=org.local_name,
        registration=org.registration,
        country=org.country,
        active=org.active,
        duplicate_of=org.duplicate_of_id,
    )


def core(value):
    for term in SUFFIXES:
        if value.endswith(term) and len(value) - len(term) >= 3:
            return value[: -len(term)]
    return value


@dataclass
class Key:
    variants: set
    email: str
    phone: str
    address: str
    registration: str
    country: str

    @classmethod
    def read(cls, profile):
        variants = {
            compact(v) for v in (profile["name"], profile["local_name"], *profile["aliases"])
        } - {""}
        phone = compact(profile["international"] or profile["phone"])
        return cls(
            variants,
            normalized(profile["email"]),
            phone if len(phone) >= 7 else "",
            compact(profile["address"]),
            compact(profile["registration"]),
            profile["country"].upper(),
        )

    def compare(self, other):
        signals = {}
        if self.variants & other.variants:
            signals["name"] = 100
        else:
            similar = max(
                (
                    ratio(core(x), core(y), score_cutoff=78)
                    for x in self.variants
                    for y in other.variants
                    if len(x) >= 3 and len(y) >= 3
                ),
                default=0,
            )
            if similar:
                signals["similar"] = min(96, round(similar))
        if (
            self.country
            and self.country == other.country
            and self.registration
            and self.registration == other.registration
        ):
            signals["registration"] = 100
        if self.email and self.email == other.email:
            signals["email"] = 85
        if self.phone and self.phone == other.phone:
            signals["phone"] = 78
        if len(self.address) >= 7 and self.address == other.address:
            signals["address"] = 64
        score = min(100, max(signals.values(), default=0) + max(0, len(signals) - 1) * 5)
        return score, signals


def stored(ws, org):
    return (
        NameDecision.objects.filter(workspace=ws)
        .filter(Q(source=org) | Q(keeper=org))
        .select_related("source", "keeper", "actor__user", "revoked_by__user")
        .order_by("-pk")
    )


def waived(org):
    rows = stored(org.workspace, org).filter(revoked_at=None, decision="distinct")
    for d in rows:
        if d.basis["left"] == facts(d.source) and d.basis["right"] == facts(d.keeper):
            yield d.keeper_id if org.pk == d.source_id else d.source_id


def matches(ws, profile, org=None):
    root = Key.read(profile)
    if not (root.variants or root.email or root.address or root.registration or root.phone):
        return []
    q = Customer.objects.filter(workspace=ws, duplicate_of=None)
    if org:
        q = q.exclude(pk=org.pk)
        if facts(org) == profile:
            q = q.exclude(pk__in=list(waived(org)))

    def stream():
        for other in q.only("id", "number", "active", "version", "duplicate_of", *FIELDS).iterator(
            chunk_size=400
        ):
            score, signals = root.compare(Key.read(facts(other)))
            if score:
                yield dict(
                    card(other),
                    score=score,
                    signals=signals,
                    address=other.address,
                    email=other.email,
                    phone=other.phone,
                    aliases=other.aliases,
                )

    return nlargest(20, stream(), key=lambda row: (row["score"], row["active"], -row["id"]))


def preview(req):
    form = Identifiers(data=req.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    try:
        fields["international"] = international(
            fields["phone"], fields["phone_country"] or fields["country"]
        )
    except ValidationError:
        fields["international"] = ""
    org = scoped(req, Customer, req.data["id"]) if req.data.get("id") else None
    return dict(results=matches(req.workspace, fields, org), international=fields["international"])


def protection(ws, source):
    # Do not use a new identity to change a live obligation or soften a credit gate.
    if source.service_cases.filter(resolved_at=None).exists():
        return "原单位有未结服务请求。"
    if source.opportunities.exclude(phase__in=["won", "lost"]).exists():
        return "原单位有跟进中的销售机会。"
    if source.subsidiaries.exists() or source.duplicates.exists():
        return "请先核实下级单位与已指向本单位的重复记录。"
    if (
        source.shipments.exclude(stage__in=(Stage.CLOSED, Stage.CANCELLED)).exists()
        or Enquiry.objects.filter(customer=source).exclude(state__in=["won", "archived"]).exists()
        or Quote.objects.filter(customer=source).exclude(state__in=["won", "void"]).exists()
    ):
        return "原单位有未结单票、委托或报价。"
    if (
        Charge.objects.filter(workspace=ws, state__in=["estimated", "invoiced"])
        .filter(
            Q(shipment__customer=source)
            | Q(service_customer=source)
            | Q(party__iexact=source.name)
            | Q(directory__party__id=source.pk)
        )
        .exists()
        or FundsOrder.objects.filter(workspace=ws, state__in=["review", "approved", "available"])
        .filter(Q(shipment__customer=source) | Q(party__iexact=source.name))
        .exists()
        or source.credit_controls.filter(state__in=["review", "active"]).exists()
    ):
        return "原单位有未结费用、资金或有效授信。"
    if (
        source.allocations.filter(state="active").exists()
        or source.stations.filter(state="open").exists()
        or source.hub_terms.filter(state__in=["review", "active"]).exists()
    ):
        return "原单位尚有生效的舱位、站点或协作约定。"
    if (
        source.sea_bookings.exclude(state__in=["cancelled", "rejected", "received"]).exists()
        or source.agency_bookings.exclude(state__in=["cancelled", "rejected", "received"]).exists()
        or AirCredential.objects.filter(customer=source, state__in=["pending", "verified"]).exists()
        or Assessment.objects.filter(party=source).exclude(state__in=["void", "posted"]).exists()
    ):
        return "原单位有关联海空运凭据或费用待处理。"
    return ""


def decide(req, source):
    data = req.data
    evidence = text_input(req, "evidence", 400)
    decision = data.get("decision")
    keeper = scoped(req, Customer, data.get("keeper"))
    if decision not in ("distinct", "duplicate") or source.pk == keeper.pk:
        raise ValidationError("请选择两条不同资料并核实处理方式。")
    if not source.active or not keeper.active or source.duplicate_of_id or keeper.duplicate_of_id:
        raise ValidationError("请仅核对两家启用的单位。")
    if str(keeper.version) != str(data.get("keeper_version")):
        raise Conflict("对方资料已更新，请重新核实。")
    if keeper.pk in set(waived(source)):
        raise ValidationError("该组合已有当前有效的结论，请先撤回原结论。")
    left, right = facts(source), facts(keeper)
    score, signals = Key.read(left).compare(Key.read(right))
    if decision == "duplicate":
        if (
            left["registration"]
            and right["registration"]
            and (
                compact(left["registration"]) != compact(right["registration"])
                or left["country"] != right["country"]
            )
        ):
            raise ValidationError("登记信息冲突，请核对法人信息。")
        if reason := protection(req.workspace, source):
            raise ValidationError(reason)
    note = NameDecision.objects.create(
        workspace=req.workspace,
        source=source,
        keeper=keeper,
        actor=req.member,
        decision=decision,
        evidence=evidence,
        basis=dict(
            left=left,
            right=right,
            source_version=source.version,
            keeper_version=keeper.version,
            score=score,
            signals=signals,
        ),
    )
    if decision == "duplicate":
        revise(source, active=False, duplicate_of=keeper)
        from ..dispatches.service import refresh
        from ..portal.grants import on_party

        on_party(req, source)
        refresh(req, source.dispatch_notices.all())
    else:
        revise(source)
    revise(keeper)
    for org in (source, keeper):
        record_event(
            req,
            org,
            "identity_review",
            check=note.pk,
            decision=decision,
            source=source.number,
            keeper=keeper.number,
            evidence=evidence,
        )
    return note


def undo(req, source):
    evidence = text_input(req, "evidence", 400)
    note = scoped(req, NameDecision, req.data.get("check"))
    if (
        note.source_id != source.pk
        or note.revoked_at
        or str(note.version) != str(req.data.get("check_version"))
    ):
        raise Conflict("结论已变更，请从原记录重新核对。")
    if note.decision == "duplicate" and source.duplicate_of_id != note.keeper_id:
        raise Conflict("关联关系已变更。")
    revise(note, revoked_at=timezone.now(), revoked_by=req.member, reason=evidence)
    if note.decision == "duplicate":
        revise(source, active=True, duplicate_of=None)
    else:
        revise(source)
    revise(note.keeper)
    for org in (source, note.keeper):
        record_event(req, org, "revoke_identity", check=note.pk, reason=evidence)
    return note
