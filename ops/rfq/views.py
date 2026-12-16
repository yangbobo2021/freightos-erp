# SPDX-FileCopyrightText: 2026 yangbobo2021
from hashlib import sha256

from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import DESK, LEADS, SALES, Conflict, require, scoped
from ..documents import download
from ..records import ReadRecords
from ..report_read import consistent_read
from . import actions, buying, routing
from .detail import details
from .models import BidDocument
from .progress import records
from .query import browse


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
        return Response(details(request, self.get_object(), now=timezone.now()))

    @action(detail=False, methods=["get"])
    def policy(self, request):
        require(request, LEADS)
        return Response(
            dict(**routing.settings(request.workspace), staff=routing.candidates(request.workspace))
        )

    @action(detail=False, methods=["post"])
    def configure(self, request):
        return Response(routing.configure(request))

    @action(detail=True, methods=["post"])
    def source(self, request, pk=None):
        return self.handle(request, buying.request_price)

    @action(detail=True, methods=["post"])
    def bid(self, request, pk=None):
        return self.handle(request, buying.reply)

    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        return self.handle(request, buying.withdraw)

    @action(detail=True, methods=["post"])
    def select(self, request, pk=None):
        return self.handle(request, buying.select)

    @action(detail=True, methods=["post"])
    def attach(self, request, pk=None):
        return self.handle(request, buying.attach)

    @action(detail=True)
    def file(self, request, pk=None):
        require(request, SALES)
        item = self.get_object()
        doc = scoped(request, BidDocument, request.query_params.get("id"))
        if doc.bid.enquiry_id != item.pk or sha256(bytes(doc.data)).hexdigest() != doc.checksum:
            raise Conflict("供应商原件不属于该询价或指纹不一致。")
        return download(doc)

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
