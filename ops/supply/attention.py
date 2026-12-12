# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import record_event, revise
from ..boards.duties import request_action, resolve_action
from .models import SupplyPlan

LIVE = ("proposed", "conflict", "review", "approved")
SUBJECTS = {"changed": "供需条件变化，请重算", "review": "复核供需计划", "conflict": "协调供需分歧"}


def latest(r):
    return r.forecasts.get(seq=r.revision)


def attention(req, r):
    path = f"/work/replenishment/{r.pk}"
    for kind in SUBJECTS:
        if kind != r.state:
            resolve_action(req, path, "plan-" + kind, "计划状态已更新 · " + r.number)
    if r.state in SUBJECTS:
        owner = None if r.state == "review" else latest(r).by
        request_action(
            req,
            path,
            "plan-" + r.state,
            f"{SUBJECTS[r.state]} · {r.number} · V{r.revision}",
            f"{r.channel} · {r.product.sku} · {r.seller.name}",
            owner=owner,
        )


def new_input(req, r, reference=""):
    if r.state in LIVE:
        revise(latest(r), state="changed")
        revise(r, state="changed")
        record_event(req, r, "replan", revision=r.revision, reference=reference)
        attention(req, r)


def changed_order(req, order, proposed=()):
    product_ids = set(order.items.values_list("product_id", flat=True))
    product_ids.update(item["product"] for item in proposed)
    for r in SupplyPlan.objects.filter(
        workspace=req.workspace, product_id__in=product_ids, channel=order.channel, state__in=LIVE
    ):
        new_input(req, r, order.number)
