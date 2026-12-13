# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Calculate retention from a locked repository, with an explicit approval per batch."""

from datetime import timedelta

from .archive import manifest
from .library import fingerprint, require


def stamp(value):
    return value.isoformat() if value else None


def review(library, *, full=False):
    library.inspect(full)
    config = library.policy
    # Activity order disambiguates multiple manual copies captured in the same tick.
    items = list(reversed(library.members.values()))
    valid = [item for item in items if not item.error]
    latest = valid[0] if valid else None
    proof = max(
        (item for item in valid if item.exercised), key=lambda item: item.exercised, default=None
    )
    next_due = latest.created + library.interval if latest else None
    next_drill = proof.exercised + library.drill if proof else None
    boundary = library.clock - timedelta(days=config["days"])
    minimum = {item.name for item in valid[: config["minimum"]]}
    members = []
    candidates = []
    for item in items:
        reasons = []
        if item.error:
            reasons.append("unverified")
        if item.name in minimum:
            reasons.append("minimum")
        if item.held:
            reasons.append("held")
        if item.created >= boundary:
            reasons.append("within_window")
        if proof and item.name == proof.name:
            reasons.append("last_exercise")
        if not reasons:
            candidates.append(item.name)
        members.append(
            dict(
                name=item.name,
                size=item.size,
                created=stamp(item.created),
                exercised=stamp(item.exercised),
                error=item.error,
                keep=reasons,
            )
        )

    blockers = []
    if len(valid) != len(items):
        blockers.append("invalid_copy")
    if not latest or library.clock >= next_due:
        blockers.append("backup_due")
    if not proof or library.clock >= next_drill:
        blockers.append("exercise_due")
    confirmation = (
        fingerprint([library.policy["id"], library.head, candidates])
        if full and not blockers and candidates
        else None
    )
    return dict(
        plan=config["id"],
        engine=config["engine"],
        as_of=stamp(library.clock),
        inspection="archive_and_inventory" if full else "inventory_and_size",
        latest=latest.name if latest else None,
        next_backup=stamp(next_due),
        last_exercise=proof.name if proof else None,
        next_exercise=stamp(next_drill),
        blocked=blockers,
        eligible=candidates,
        confirm=confirmation,
        copies=members,
    )


def prune(library, token, reason):
    # Require current, verified, unchanged scope even if preview was just produced.
    policy = review(library, full=True)
    require(
        policy["confirm"] and token == policy["confirm"],
        "Retention is blocked or the reviewed set changed. Run preview again.",
    )
    for name in policy["eligible"]:
        item = library.item(name)
        path = library.check(item)
        # A failed removal leaves this copy protected as unfinished in the log.
        library.log("retiring", name, confirmation=token, reason=reason)
        path.unlink()
        manifest(path).unlink()
        library.log("removed", name, confirmation=token)
    return policy["eligible"]
