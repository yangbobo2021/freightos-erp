# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Membership, Role
from ops.yard.common import SERVICES

from .boards import BoardCase
from .cartage import point

PROOF = dict(evidence="Manager approval H28")


class YardCase(BoardCase):
    extensions = ("yard", "road")

    def setUp(self):
        super().setUp()
        self.keeper = self.member(Role.WAREHOUSE)
        self.dispatch = self.member(Role.DISPATCH)
        self.gate = self.member(Role.GATE)
        self.lead = self.member(Role.MANAGER)
        self.clerk = Membership.objects.get(user=self.gate)
        self.now = timezone.now().replace(microsecond=0, second=0)
        self.carrier = self.create("customers", dict(name="Wheels"))
        self.customer = self.create("customers", dict(name="Spring"))
        self.p = self.location()
        self.y = self.site()
        self.proof = PROOF

    def party(self, user=None, ws=None):
        self.use(user or self.owner, ws or self.workspace)

    def at(self, m=0):
        return (self.now + timedelta(minutes=m)).isoformat()

    def receipt(self, m=-1, ref="GATE-1", **kw):
        return dict(dict(at=self.at(m), reference=ref, **PROOF), **kw)

    def location(self, tag="WEST", **kw):
        return self.add("road-places", point(tag, **dict(dict(kind="depot"), **kw)))

    def site(self, tag="Y1", place=None, code=201, **kw):
        data = dict(
            site=(place or self.p)["id"],
            code=tag,
            kind="multi",
            services=[dict(service=x) for x in SERVICES],
            **PROOF,
        )
        return self.add("yards", dict(data, **kw), code)

    def grant(self, y=None, code=200):
        return self.act(y or self.y, "grant", dict(clerk=self.clerk.pk, **PROOF), code)

    def facility(self, tag="G1", kind="gate", yard=None, code=201, **kw):
        return self.add(
            "yard-points",
            dict(
                dict(
                    yard=(yard or self.y)["id"], code=tag, area="A", kind=kind, gross=50000, **PROOF
                ),
                **kw,
            ),
            code,
        )

    def stack(self, tag="S111", tier=1, row=1, bay=1, sizes=("40GP",), code=201, **kw):
        return self.facility(
            tag,
            "stack",
            code=code,
            bay=bay,
            row=row,
            tier=tier,
            equipment=[dict(equipment=x) for x in sizes],
            **kw,
        )

    def block(self, p, a, b, code=200):
        return self.act(p, "close", dict(start=self.at(a), end=self.at(b), **PROOF), code)

    def reopen(self, p, code=200):
        return self.act(p, "reopen", dict(block=self.extra(p)["open_blocks"][0], **PROOF), code)

    def lanes(self, yard=None):
        self.entry = self.facility("G1", "gate", yard, direction="in")
        self.exit = self.facility("G2", "gate", yard, direction="out")
        self.dock = self.facility("D1", "dock", yard)
        self.scale = self.facility("W1", "scale", yard)

    def request_data(self, tag="T1", m=-300, span=210, **kw):
        return dict(
            dict(
                yard=self.y["id"],
                customer=self.customer["id"],
                carrier=self.carrier["id"],
                reference="REF" + tag,
                plate="PL " + tag,
                driver="D-" + tag,
                vehicle="rigid",
                service="unload",
                gross=12000,
                height="3.5",
                cargo=2500,
                duration=30,
                earliest=self.at(m),
                latest=self.at(m + span),
            ),
            **kw,
        )

    def options(self, *args, **kw):
        return self.add("yard-visits", self.request_data(*args, **kw), 200, "slots")["preview"][
            "options"
        ]

    def pick_slot(self, *args, **kw):
        choices = self.options(*args, **kw)
        self.assertTrue(choices)
        return dict(choices[0]["values"], **self.proof)

    def book(self, *args, **kw):
        return self.add("yard-visits", self.pick_slot(*args, **kw))

    def alternative(self, r, m=-160, span=120):
        options = self.act(r, "reschedule", dict(earliest=self.at(m), latest=self.at(m + span)))[
            "preview"
        ]["options"]
        self.assertTrue(options)
        return dict(options[0]["values"], **self.proof)

    def checkin(self, r, tag="T1", m=-300, code=200, **kw):
        self.act(
            r,
            "arrive",
            dict(
                self.receipt(
                    m, "ID" + tag, appointment="REF" + tag, driver="d" + tag, plate="PL-" + tag
                ),
                **kw,
            ),
            code,
        )

    def move(self, r, position, m, action="begin", code=200, ref=None):
        self.act(r, action, self.receipt(m, ref or f"{position}-{m}", position=position), code)

    def finish(self, r, position, m, code=200, ref=None):
        self.move(r, position, m, "finish", code, ref)

    def handle(self, r, position, m, n=5):
        self.move(r, position, m)
        self.finish(r, position, m + n)

    def inside(self, r, tag="T1", m=-300, **kw):
        self.checkin(r, tag, m, **kw)
        self.handle(r, "G1", m)

    def weigh(self, r, weight, m, ref, code=200):
        self.act(r, "ticket", self.receipt(m, ref, gross=weight), code)

    def assess(self, r, ticket, m, code=200, decision="accept"):
        self.act(
            r, "assess", self.receipt(m, "CA" + str(m), ticket=ticket, decision=decision), code
        )
