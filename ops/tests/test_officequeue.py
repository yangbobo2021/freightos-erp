# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.handover.models import OfficeLink
from ops.models import Shipment
from ops.ownership.models import DutySpan

from .packets import ArrivalCase


class TransferWork(ArrivalCase):
    def pending(self, **kw):
        rows = self.call("get", "decisions", kw)["results"]
        return {x["kind"]: x for x in rows if x["kind"].startswith("transfer-")}

    def related(self, job):
        rows = self.call("get", "related/shipments/" + str(job))
        return [g for g in rows if g["slug"].startswith("transfers-")]

    def test_independent_review_then_incoming_and_local_search_isolation(self):
        x = self.draft()
        self.assertEqual(self.pending(), {})
        self.use(self.operator, self.workspace)
        self.assertEqual(self.pending(), {})
        self.use(self.issuing_lead, self.workspace)
        task = self.pending(scope="review")["transfer-review"]
        self.assertIn(self.job["number"], task["refs"])
        self.assertEqual(task["path"], self.related(self.job["id"])[0]["records"][0]["to"])
        self.use(self.owner, self.remote)
        self.assertEqual(self.pending(), {})
        self.assertEqual(self.call("get", "transfers")["count"], 0)
        self.assertFalse(
            DutySpan.objects.filter(workspace=self.remote, resource="arrivaltransfer").exists()
        )
        x = self.publish(x)
        arrival = self.pending(q=x["number"])["transfer-arrival"]
        self.assertEqual(arrival["path"], f"/handover/in/{x['id']}")
        self.assertNotIn("Private buyer", str(arrival))
        link = f"responsibilities/arrivaltransfer/{x['id']}"
        inbound = self.call("get", link)
        self.assertNotIn("Private buyer", str(inbound))
        self.assertEqual(inbound["item"]["member"], arrival["responsibility"]["member"])
        self.assertEqual(inbound["item"]["id"], arrival["responsibility"]["id"])
        duty = DutySpan.objects.get(pk=inbound["item"]["id"])
        self.assertEqual(duty.workspace_id, duty.owner.workspace_id)
        self.assertEqual(duty.workspace_id, self.remote.pk)
        self.assertIsNone(duty.shipment)
        self.assertIsNone(duty.actor_id)
        self.receive(x, self.read(x))
        self.assertTrue(self.call("get", link)["ended"])
        self.assertEqual(self.pending(), {})
        job = Shipment.objects.get(workspace=self.remote)
        incoming = self.related(job.pk)[0]
        self.assertEqual(incoming["url"], f"/handover/in?shipment={job.pk}")
        self.assertEqual(incoming["records"][0]["to"], arrival["path"])
        Shipment.objects.filter(pk=job.pk).update(number="DEST-LOCAL-096")
        self.assertEqual(self.call("get", "transfers", dict(q="DEST-LOCAL-096"))["count"], 1)
        self.use(self.owner, self.workspace)
        self.call("get", link, status=404)
        self.assertEqual(
            self.call("get", "transfers", dict(direction="out", q="DEST-LOCAL-096"))["count"], 0
        )
        self.assertEqual(self.pending(), {})
        self.use(self.member("finance"), self.workspace)
        self.assertEqual(self.related(self.job["id"]), [])
        self.assertEqual(self.pending(), {})
        self.use(self.member("service"), self.workspace)
        self.assertEqual(self.related(self.job["id"])[0]["slug"], "transfers-out")
        self.assertEqual(self.pending(), {})

    def test_return_prompts_author_until_corrected_and_expiry_retires_alerts(self):
        x = self.publish(self.draft())
        self.act_on(x, "return", result="cargo")
        self.use(self.owner, self.workspace)
        self.assertTrue(self.pending(scope="mine")["transfer-return"]["mine"])
        y = self.draft(previous=x["id"])
        self.assertEqual(self.pending(), {})
        self.use(self.issuing_lead, self.workspace)
        self.assertEqual(self.pending()["transfer-review"]["number"], y["number"])
        y = self.publish(y)
        self.assertEqual(self.pending()["transfer-arrival"]["number"], y["number"])
        OfficeLink.objects.update(state="closed")
        self.assertEqual(self.pending(), {})
        self.use(self.owner, self.workspace)
        groups = self.related(self.job["id"])
        self.assertEqual([v["state"][0] for v in groups[0]["records"]], ["待接收", "历史版本"])
