# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.hubs.models import HandOff
from ops.models import Role, Task
from ops.warehouse.models import Relay, RelayEvent, RelayPiece

from .test_hubs import HubCase
from .warehouse import bin_data, house_data


class RelayTests(HubCase):
    extensions = HubCase.extensions + ("stock", "supply")

    def setUp(self):
        super().setUp()
        self.site = self.add(
            "warehouses",
            house_data(
                "H1",
                kind="station",
                place="CNCAN",
                zone="Asia/Shanghai",
                station=self.stations[1]["id"],
            ),
        )
        self.rack = self.add("bins", bin_data(self.site, "R1", "relay"))
        self.stage = self.add("bins", bin_data(self.site, "S1", "relay_stage"))
        self.proof = {"evidence": "Scans checked"}

    def waybills(self, n=1):
        pairs = []
        for _ in range(n):
            j = self.job()
            plan = self.plan(j)
            self.depart(j)
            pairs.append((j, plan))
        self.send(self.first, 1)
        result = []
        for j, plan in pairs:
            entry = self.receive(self.first, j, 2)
            self.close(self.first, entry)
            r = Relay.objects.get(passage_id=entry)
            result.append(
                (
                    j,
                    plan,
                    dict(
                        link=f"/work/relay/{r.pk}",
                        id=r.pk,
                        mark=HandOff.objects.get(passage_id=entry).pk,
                    ),
                )
            )
        return result

    def piece(self, tag):
        obj = RelayPiece.objects.get(tag=tag)
        return dict(link=f"/work/relay-packages/{obj.pk}", id=obj.pk)

    def receive_wh(self, relay, tag="BOX1", code=200, **kw):
        row = dict(
            dict(
                tag=tag,
                packages=2,
                weight="70.01",
                volume=2,
                bin=self.rack["id"],
                mark=relay["mark"],
            ),
            **kw,
        )
        self.act(relay, "receive", dict(items=[row], at=self.at(2.05), **self.proof), code)
        if code == 200:
            self.act(relay, "tally", self.proof)
            return self.piece(tag)

    def move(self, p, group="", code=200):
        self.act(
            p,
            "move",
            dict(
                scan=self.extra(p)["tag"],
                group=group,
                source="R1",
                target="S1",
                bin=self.stage["id"],
                at=self.at(2.3),
                **self.proof,
            ),
            code,
        )

    def load(self, p, container="", run=None, code=200, t=2.4):
        self.act(
            p,
            "load",
            dict(
                scan=self.extra(p)["tag"],
                run=(run or self.second)["number"],
                container=container,
                at=self.at(t),
                **self.proof,
            ),
            code,
        )

    def test_road_to_air_partial_loading_split_and_balances(self):
        j, plan, r = self.waybills()[0]
        self.assertEqual(self.extra(r)["state"], "expected")
        self.send(self.second, 3, 400)
        self.receive_wh(r, packages=3, code=400)
        self.receive_wh(r, weight="70.02", code=400)
        pack = self.receive_wh(r)
        self.assertEqual(self.extra(self.rack)["weight"], "70.01")
        pieces = [
            dict(tag="A", packages=1, weight=35, volume=1),
            dict(tag="B", packages=1, weight=35, volume=1),
        ]
        split = dict(scan="BOX1", items=pieces, at=self.at(2.2), **self.proof)
        self.act(pack, "split", split, 400)
        pieces[1]["weight"] = "35.01"
        self.act(pack, "split", split)
        self.assertEqual(self.extra(pack)["state"], "split")
        self.assertEqual(self.extra(r)["packages"], 2)
        a = self.piece("A")
        b = self.piece("B")
        self.move(a)
        self.load(a)
        self.send(self.second, 3, 400)
        self.assertEqual(self.extra(a)["state"], "loaded")
        self.move(b)
        self.load(b)
        self.assertEqual(self.extra(self.stage)["weight"], "70.01")
        self.send(self.second, 3)
        self.assertEqual(self.extra(r)["state"], "sent")
        self.assertEqual(self.extra(self.stage)["weight"], "0")
        self.assertFalse(Task.objects.filter(source="transit-store", completed_at=None).exists())
        self.close(self.second, self.receive(self.second, j, 5))
        self.advance(j, "arrived")

    def test_two_ways_one_staged_container_and_whole_run_rollback(self):
        first, second = self.waybills(2)
        a = self.receive_wh(first[2], "A")
        self.receive_wh(second[2], "A", code=409)
        b = self.receive_wh(second[2], "B")
        self.move(a)
        self.load(a)
        self.send(self.second, 3, 400)
        self.assertEqual(self.extra(a)["state"], "loaded")
        self.assertFalse(RelayEvent.objects.filter(kind="dispatch").exists())
        self.act(a, "unload", dict(scan="A", at=self.at(2.5), **self.proof))
        self.act(
            a,
            "move",
            dict(
                scan="A",
                source="S1",
                target="S1",
                bin=self.stage["id"],
                group="PL",
                at=self.at(2.55),
                **self.proof,
            ),
        )
        self.move(b, group="PL")
        self.load(a, "OTHER", code=400, t=2.7)
        self.load(a, "PL", t=2.7)
        self.assertEqual(self.extra(b)["state"], "loaded")
        self.send(self.second, 3)
        self.assertEqual(RelayPiece.objects.filter(group="PL", state="sent").count(), 2)

    def test_hold_requires_second_actor_and_rerouting_invalidates_load(self):
        j, plan, r = self.waybills()[0]
        a = self.receive_wh(r, "A")
        self.act(a, "hold", dict(at=self.at(2.1), **self.proof))
        self.move(a, code=400)
        self.act(a, "resolve", dict(at=self.at(2.2), **self.proof), 400)
        self.use(self.member(Role.MANAGER), self.workspace)
        self.act(a, "resolve", dict(at=self.at(2.2), **self.proof))
        self.move(a)
        self.load(a)
        self.act(self.second, "cancel", self.proof)
        alt = self.run_at(1, 2, 4, 6, "air", "Recovery")
        proposal = self.act(plan, "rebook", {"ready": self.at(2.6), "deadline": self.at(6)})[
            "preview"
        ]["options"][0]["values"]
        self.act(plan, "change", dict(proposal, **self.proof))
        self.send(alt, 4, 400)
        self.act(a, "unload", dict(scan="A", at=self.at(2.9), **self.proof))
        self.load(a, t=3, code=400)
        self.load(a, run=alt, t=3)
        self.send(alt, 4)
        self.assertEqual(self.extra(a)["state"], "sent")

    def test_reversed_entry_leaves_trace_and_allows_corrected_labels(self):
        j, plan, r = self.waybills()[0]
        data = dict(
            tag="INITIAL", packages=2, weight=52, volume=2, bin=self.rack["id"], mark=r["mark"]
        )
        self.act(r, "receive", dict(items=[data], at=self.at(2.05), **self.proof))
        self.act(r, "tally", self.proof, 400)
        old = self.piece("INITIAL")
        self.act(old, "void", dict(scan="INITIAL", at=self.at(2.06), **self.proof))
        self.assertEqual(self.extra(r)["packages"], 0)
        self.act(
            r, "receive", dict(items=[dict(data, weight="70.01")], at=self.at(2.1), **self.proof)
        )
        self.act(r, "tally", self.proof)
        self.assertEqual(self.extra(r)["packages"], 2)
        self.assertEqual(self.extra(old)["state"], "void")
