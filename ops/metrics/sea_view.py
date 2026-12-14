# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A drill-through from the local forward book. No carrier or customer contact."""

from datetime import timedelta

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Conflict, Scoped, require, scoped
from ..report_read import consistent_read
from .engine import page
from .sea_history import DAYS, MIN_TAIL
from .sea_watch import bookings, examine
from .views import READERS


class ForwardDetail(Scoped, APIView):
    @consistent_read
    def get(self, request, pk):
        require(request, READERS)
        ws = request.workspace
        b = scoped(request, bookings(ws), pk)
        day = timezone.localdate()
        review = examine(ws, b, day)
        params = request.query_params
        signature = review.signature
        if params.get("signature") and params["signature"] != signature:
            raise Conflict("订舱、待办或历史样本已变，请按当前依据重新核对。")
        n, limit = page(params, limit=20)
        return Response(
            dict(
                **review.data(),
                day=str(day),
                start=str(day - timedelta(days=DAYS)),
                end=str(day - timedelta(days=1)),
                zone=ws.time_zone,
                page=n,
                limit=limit,
                minimum=MIN_TAIL,
                signature=signature,
                excluded=b.pk in review.cohort.index,
                samples=review.cohort.sample(b.pk, (n - 1) * limit, limit),
            )
        )
