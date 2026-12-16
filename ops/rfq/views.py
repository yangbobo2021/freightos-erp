# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import DESK, LEADS, SALES, require
from ..application.clarify import REQUIRED, questions
from ..documents import conflicts
from ..records import ReadRecords
from ..report_read import consistent_read
from ..sales.service import summary
from ..sales.views import person
from . import actions, routing
from .progress import project, records, reference, released
from .query import browse


def details(req, item):
    now = timezone.now()
    row = project(item, now, role=req.member.role)
    issues = conflicts(item) if not item.reviewed_by_id else []
    missing = [k for k in (*REQUIRED, "weight", "volume") if not item.fields.get(k) or k in issues]
    row.update(
        as_of=now,
        zone=req.workspace.time_zone,
        fields=item.fields,
        reviewed=bool(item.reviewed_by_id),
        missing=missing,
        conflicts=issues,
        portal=bool(item.portal_id),
        draft=questions(dict(block="missing", facts=item.fields, missing=missing))
        if row["active"]
        else {},
        attachment_count=item.attachments.filter(replaced_by=None).count(),
        questions=list(item.questions.values("id", "message", "created_at", "answered_id")),
        replies=list(
            item.replies.values("id", "subject", "created_at", "edition").order_by("-edition")
        ),
    )
    if req.member.role not in SALES:
        return row
    case = getattr(item, "rfq", None)
    opp = getattr(item, "opportunity", None)
    quotes = []
    for q in item.alternatives:
        r = released(q)
        quotes.append(
            dict(
                **summary(q),
                predecessor=q.predecessor_id,
                approval=q.approved_at,
                issued_at=r.created_at if r else None,
                decision=r.status if r else None,
                follow_on=r.follow_on if r else None,
                replied_on=r.replied_on if r else None,
                accepted_at=q.accepted_at,
            )
        )
    row.update(
        file=case.pk if case else None,
        rule=case.rule if case else {},
        basis=reference(item),
        sales_number=opp.number if opp else "",
        follow_on=opp.next_on if opp else None,
        next_at=case.next_at if case else None,
        follow=case.next_step if case else "",
        staff=routing.candidates(req.workspace, item.customer_id)
        if row["active"] or row["stage"] == "lost"
        else [],
        offers=quotes,
        alternatives=actions.open_versions(item),
        events=[
            dict(
                id=e.pk,
                actor=person(e.actor),
                at=e.created_at,
                kind=e.kind,
                evidence=e.evidence,
                details=e.details,
            )
            for e in item.rfq_events.select_related("actor__user")
        ],
    )
    return row


class Enquiries(ReadRecords):
    write_roles = SALES
    action_roles = {"reopen": LEADS, "configure": LEADS}

    def get_queryset(self):
        require(self.request, DESK)
        return records(self.request.workspace, details=True)

    @consistent_read
    def list(self, request):
        return Response(browse(request, request.query_params))

    @consistent_read
    def retrieve(self, request, pk=None):
        return Response(details(request, self.get_object()))

    @action(detail=False, methods=["get"])
    def policy(self, request):
        require(request, LEADS)
        return Response(
            dict(**routing.settings(request.workspace), staff=routing.candidates(request.workspace))
        )

    @action(detail=False, methods=["post"])
    def configure(self, request):
        return Response(routing.configure(request))

    def handle(self, request, method):
        item = self.get_object()
        result = method(request, item)
        return Response(dict(id=item.pk, number=item.number, **(result or {})))

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        return self.handle(request, actions.assign)

    @action(detail=True, methods=["post"])
    def contact(self, request, pk=None):
        return self.handle(request, actions.contact)

    @action(detail=True, methods=["post"])
    def promise(self, request, pk=None):
        return self.handle(request, actions.promise)

    @action(detail=True, methods=["post"])
    def loss(self, request, pk=None):
        return self.handle(request, actions.loss)

    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        return self.handle(request, actions.reopen)
