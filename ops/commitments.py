# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Date-only arrival commitments use the forwarding office's calendar."""

from datetime import date


def due(job):
    days = [d.deadline for d in job.order_batches.all() if d.state != "void" and d.deadline]
    if job.quote_id and (requested := job.quote.timing.get("requested")):
        days.append(date.fromisoformat(requested))
    return min(days, default=None)
