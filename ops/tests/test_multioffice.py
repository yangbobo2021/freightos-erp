# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An employee serving several forwarding desks keeps a single account."""

from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

from django.utils.timezone import localdate
from rest_framework.test import APIClient

from ops.models import Audit, Charge, Customer, Membership, Role, Shipment

from .base import BusinessCase
from .portal import PortalCase
from .test_branches import Comparing


class Invitations(Comparing, BusinessCase):
    def test_join_and_rejoin_returns_the_redeemed_workspace_not_list_order(self):
        branch = self.branch()
        user = self.member("ops")
        employee = APIClient()
        employee.force_login(user)
        roles = {self.workspace.pk: "ops"}
        for ws, role in (
            (branch, "finance"),
            (self.remote, "sales"),
            (self.workspace, "viewer"),
            (branch, "ops"),
        ):
            self.use(self.owner, ws)
            if ws.pk in roles:
                current = Membership.objects.get(workspace=ws, user=user)
                self.call(
                    "post",
                    "team",
                    dict(action="member", id=current.pk, role=current.role, active=False),
                    200,
                    current.version,
                )
                visible = employee.get("/api/session/").json()
                self.assertEqual(
                    {r["id"]: r["role"] for r in visible["workspaces"]},
                    {k: v for k, v in roles.items() if k != ws.pk},
                )
            offer = self.create("team", dict(action="invite", role=role))
            payload = dict(action="join", token=offer["token"])
            response = employee.post("/api/session/", payload)
            self.assertEqual(response.status_code, 200)
            profile = response.json()
            self.assertEqual(profile["joined"], {"kind": "workspace", "id": ws.pk})
            self.assertEqual(profile["user"]["id"], user.pk)
            roles[ws.pk] = role
            self.assertCountEqual(
                [(r["id"], r["role"]) for r in profile["workspaces"]], list(roles.items())
            )
            self.assertEqual(employee.post("/api/session/", payload).status_code, 400)
            refreshed = employee.get("/api/session/").json()
            self.assertNotIn("joined", refreshed)
            self.assertCountEqual(
                [(r["id"], r["role"]) for r in refreshed["workspaces"]], list(roles.items())
            )
        self.assertCountEqual(
            Membership.objects.filter(user=user).values_list(
                "workspace_id", "role", "active", "version"
            ),
            [
                (self.workspace.pk, "viewer", True, 3),
                (branch.pk, "ops", True, 3),
                (self.remote.pk, "sales", True, 1),
            ],
        )


class CustomerInvitations(PortalCase):
    def test_multiple_pending_customer_grants_remain_separate_and_return_the_claimed_grant(self):
        user = APIClient()
        references = []
        for org in (self.owner_org, self.other):
            invite = self.invite(org, permissions=["track"])
            _, profile = self.claim(invite, visitor=user)
            references.append(invite["id"])
            self.assertEqual(profile["joined"], {"kind": "portal", "id": invite["id"]})
            self.assertEqual(
                [(r["id"], r["state"], r["permissions"]) for r in profile["portals"]],
                [(k, "pending", []) for k in references],
            )
            self.assertFalse(profile["workspaces"])
            self.assertNotIn("joined", user.get("/api/session/").json())
            self.claim(invite, 400, visitor=user)
        self.assertNotEqual(*references)


class OfficeScope(Comparing, BusinessCase):
    @staticmethod
    def setup_row(customer, job, amount):
        return dict(
            shipment=job["id"],
            item="Freight",
            direction="AR",
            party=customer["name"],
            currency="USD",
            amount=amount,
        )

    def setUp(self):
        super().setUp()
        self.west = self.branch()
        self.offices = (self.workspace, self.west, self.remote)
        self.rows = {}
        # All three offices use the same business number sequence and external reference.
        for i, office in enumerate(self.offices):
            self.use(self.owner, office)
            local = []
            for part in (1, 2):
                name = ("North", "West", "South")[i] + " Client " + str(part)
                customer = self.create("customers", dict(name=name, contact="Local desk " + name))
                job = self.create(
                    "shipments",
                    dict(
                        customer=customer["id"],
                        reference="REF-" + str(part),
                        equipment="20GP",
                        quantity=part,
                        origin="CNSHA",
                        destination="USLAX",
                    ),
                )
                amount = f"{(i + 1) * 11000 + part}.65"
                fee = self.create("charges", self.setup_row(customer, job, amount))
                local.append((customer, job, fee))
            self.rows[office.pk] = local
        self.use(self.owner, self.workspace)

    def move(self, office):
        self.client.credentials(HTTP_X_WORKSPACE=str(office.pk))

    def test_office_switch_reads_only_local_parties_jobs_and_money_with_colliding_numbers(self):
        user = self.member("finance")
        Membership.objects.create(workspace=self.west, user=user, role="ops")
        Membership.objects.create(workspace=self.remote, user=user, role="pricing")
        self.use(user, self.workspace)
        self.assertEqual(
            len({row[1]["number"] for records in self.rows.values() for row in records}), 2
        )
        for office in (self.workspace, self.west, self.remote, self.west, self.workspace):
            self.move(office)
            visible = office != self.west
            local = self.rows[office.pk]
            foreign = [r for k, rows in self.rows.items() if k != office.pk for r in rows]
            customers = self.call("get", "customers")
            jobs = self.call("get", "shipments")
            self.assertEqual(customers["count"], 2)
            self.assertEqual(
                {r["id"]: r["name"] for r in customers["results"]},
                {c["id"]: c["name"] for c, j, f in local},
            )
            self.assertEqual(jobs["count"], 2)
            self.assertEqual(
                {r["id"]: r["customer"] for r in jobs["results"]},
                {j["id"]: c["id"] for c, j, f in local},
            )
            data = [customers, jobs]
            for c, j, f in local:
                contact = self.call("get", f"customers/{c['id']}")
                self.assertEqual(
                    (contact["id"], contact["name"], contact["contact"]),
                    (c["id"], c["name"], c["contact"]),
                )
                job = self.call("get", f"shipments/{j['id']}")
                results = self.call("get", "search", dict(q=j["number"], kind="shipments"))
                self.assertEqual(
                    [(r["id"], r["number"]) for r in results], [(j["id"], j["number"])]
                )
                self.assertEqual(
                    (job["id"], job["customer"], job["customer_name"]),
                    (j["id"], c["id"], c["name"]),
                )
                if visible:
                    self.assertEqual(job["totals"]["USD"]["ar"], f["amount"])
                else:
                    self.assertEqual(job["totals"], {})
                data.extend([contact, job, results])
            for c, j, f in foreign:
                self.call("get", f"customers/{c['id']}", status=404)
                self.call("get", f"shipments/{j['id']}", status=404)
                self.call("get", f"charges/{f['id']}", status=404 if visible else 403)
            totals = self.call("get", "overview")
            meta = self.call("get", "performance", {"meta": 1})
            labels = {x["key"] for x in meta["reports"]}
            self.assertEqual("profit" in labels, visible)
            volume = self.call("get", "performance", dict(report="volume"))
            self.assertEqual(
                {x["href"] for x in volume["results"]},
                {f"/shipments/{j['id']}" for c, j, f in local},
            )
            data.extend([totals, meta, volume])
            if visible:
                fees = self.call("get", "charges")
                self.assertEqual(
                    {x["id"]: x["amount"] for x in fees["results"]},
                    {f["id"]: f["amount"] for c, j, f in local},
                )
                expected = "22004.30" if office == self.workspace else "66004.30"
                self.assertEqual(totals["totals"]["USD"]["ar"], expected)
                data.append(fees)
            else:
                self.call("get", "charges", status=403)
                self.call("get", "performance", dict(report="profit"), 400)
                self.assertEqual(totals["totals"], {})
                for c, j, f in local:
                    self.assertNotIn(f["amount"], str(data))
            for c, j, f in foreign:
                self.assertNotIn(c["name"], str(data))
                self.assertNotIn(c["contact"], str(data))
                self.assertNotIn(f["amount"], str(data))

    def test_every_forwarding_role_on_the_second_desk_keeps_its_business_and_money_permissions(
        self,
    ):
        user = self.member("viewer")
        position = Membership.objects.create(workspace=self.west, user=user, role="viewer")
        manager = self.client
        drafts = {}
        for office in self.offices:
            self.move(office)
            charge = self.rows[office.pk][0][2]
            line = dict(charge=charge["id"], version=charge["version"], amount=charge["amount"])
            drafts[office.pk] = self.create(
                "bills", dict(issue_on="2026-09-04", due_on="2026-10-03", lines=[line])
            )
        self.assertEqual(len({d["id"] for d in drafts.values()}), 3)
        bill = drafts[self.west.pk]
        manager.credentials(HTTP_X_WORKSPACE=str(self.west.pk))
        employee = APIClient()
        employee.force_login(user)
        roles = (
            "admin",
            "manager",
            "ops",
            "viewer",
            "service",
            "sales",
            "pricing",
            "customs",
            "warehouse",
            "dispatch",
            "accountant",
            "finance",
            "auditor",
            "hr",
        )
        self.assertEqual(set(Role.values), set(roles) | {"driver", "counter", "handler", "gate"})
        branch_a, branch_b = self.rows[self.west.pk]
        c, job, fee = branch_a
        key = position.version
        expected_created = []
        expected_charges = []
        for role in roles:
            self.client = manager
            self.call(
                "post",
                "team",
                dict(action="member", id=position.pk, role=role, active=True),
                version=key,
            )
            key += 1
            self.client = employee
            self.move(self.west)
            profile = self.call("get", "session")
            self.assertEqual(
                {r["id"]: r["role"] for r in profile["workspaces"]},
                {self.workspace.pk: "viewer", self.west.pk: role},
            )
            self.assertEqual(
                set(next(x["roles"] for x in profile["workspaces"] if x["id"] == self.west.pk)),
                set(roles),
            )
            money = role in {
                "admin",
                "manager",
                "sales",
                "pricing",
                "finance",
                "accountant",
                "auditor",
            }
            post = role in {"admin", "manager", "finance", "accountant"}
            desk = role in {"admin", "manager", "ops", "sales", "pricing", "service"}
            if role == "hr":
                for path in (
                    "customers",
                    "shipments",
                    "overview",
                    "performance",
                    "charges",
                    "bills",
                    "search",
                ):
                    self.call("get", path, status=403)
            else:
                detail = self.call("get", f"shipments/{job['id']}")
                self.assertEqual((detail["id"], detail["customer_name"]), (job["id"], c["name"]))
                if money:
                    listing = self.call("get", "bills")
                    self.assertEqual(listing["count"], 1)
                    self.assertEqual(
                        [(b["id"], b["amount"]) for b in listing["results"]],
                        [(bill["id"], fee["amount"])],
                    )
                    current = self.call("get", f"bills/{bill['id']}")
                    self.assertEqual(
                        [(line["charge"], line["amount"]) for line in current["lines"]],
                        [(fee["id"], fee["amount"])],
                    )
                    for office in (self.workspace, self.remote):
                        self.call("get", f"bills/{drafts[office.pk]['id']}", status=404)
                    self.assertEqual(detail["totals"]["USD"]["ar"], fee["amount"])
                    self.assertEqual(
                        self.call("get", f"charges/{fee['id']}")["amount"], fee["amount"]
                    )
                else:
                    self.assertEqual(detail["totals"], {})
                    self.assertNotIn(fee["amount"], str(detail))
                    self.call("get", f"charges/{fee['id']}", status=403)
                    self.call("get", "bills", status=403)
            if not money:
                self.call("get", f"bills/{bill['id']}", status=403)
            job_ref = "ROLE-" + role
            created = self.call(
                "post",
                "shipments",
                dict(
                    customer=c["id"],
                    equipment="20GP",
                    quantity=1,
                    reference=job_ref,
                    origin="CNSHA",
                    destination="USLAX",
                ),
                201 if desk else 403,
            )
            if desk:
                self.assertEqual((created["reference"], created["customer"]), (job_ref, c["id"]))
                expected_created.append((self.west.pk, created["id"], job_ref, c["id"]))
            posting = self.setup_row(branch_b[0], branch_b[1], "12.35")
            posting["item"] = job_ref
            written = self.call("post", "charges", posting, 201 if post else 403)
            if post:
                self.assertEqual(
                    (written["shipment"], written["item"], written["amount"]),
                    (branch_b[1]["id"], job_ref, "12.35"),
                )
                expected_charges.append((self.west.pk, written["id"], job_ref, branch_b[1]["id"]))
            self.move(self.workspace)
            self.call("get", "charges", status=403)
            self.call("get", "bills", status=403)
            self.call("get", f"bills/{drafts[self.workspace.pk]['id']}", status=403)
            self.call("post", "customers", dict(name=job_ref), 403)
            self.call("get", f"shipments/{job['id']}", status=404)
        self.assertCountEqual(
            Shipment.objects.filter(reference__startswith="ROLE-").values_list(
                "workspace_id", "pk", "reference", "customer_id"
            ),
            expected_created,
        )
        self.assertCountEqual(
            Charge.objects.filter(item__startswith="ROLE-").values_list(
                "workspace_id", "pk", "item", "shipment_id"
            ),
            expected_charges,
        )
        self.assertFalse(Customer.objects.filter(name__startswith="ROLE-").exists())
        events = Audit.objects.filter(
            resource="membership", target=position.pk, workspace=self.west, action="permission"
        ).order_by("pk")
        self.assertEqual(
            [(e.user_id, e.changes) for e in events],
            [
                (
                    self.owner.pk,
                    dict(before=dict(role=previous, active=True), role=role, active=True),
                )
                for previous, role in zip(("viewer", *roles[:-1]), roles, strict=True)
            ],
        )
        position.refresh_from_db()
        self.assertEqual((position.role, position.active, position.version), (roles[-1], True, key))

    def test_local_days_and_authority_follow_each_switch_revoke_and_retry(self):
        employee = self.member("ops")
        worker = APIClient()
        worker.force_login(employee)
        admin = self.client
        self.client = worker
        self.move(self.west)
        self.call("get", "overview", status=403)
        position = Membership.objects.create(workspace=self.west, user=employee, role="sales")
        instant = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)

        def office_date(value=None, timezone=None):
            return localdate(value or instant, timezone)

        with patch("django.utils.timezone.localdate", side_effect=office_date):
            for ws, date in (
                (self.west, "2026-12-16"),
                (self.workspace, "2026-12-17"),
                (self.west, "2026-12-16"),
            ):
                self.move(ws)
                self.assertEqual(self.call("get", "overview")["date"], date)
                self.assertEqual(
                    self.call("get", "performance", {"report": "volume"})["scope"]["through"], date
                )
        key = str(uuid4())

        def save(ws, status):
            self.move(ws)
            return self.call(
                "post", "customers", dict(name="Together"), status, HTTP_IDEMPOTENCY_KEY=key
            )

        created = {ws.pk: save(ws, 201) for ws in (self.workspace, self.west)}
        self.assertNotEqual(created[self.workspace.pk]["id"], created[self.west.pk]["id"])
        for ws in (self.west, self.workspace):
            self.assertEqual(save(ws, 201), created[ws.pk])
            self.assertEqual(
                Customer.objects.get(workspace=ws, name="Together").pk, created[ws.pk]["id"]
            )
        for i, (role, active) in enumerate(
            (("viewer", True), ("viewer", False), ("ops", True), ("sales", True)), 1
        ):
            self.client = admin
            self.move(self.west)
            self.call(
                "post",
                "team",
                dict(action="member", id=position.pk, role=role, active=active),
                version=i,
            )
            self.client = worker
            self.move(self.west)
            workspaces = {r["id"]: r["role"] for r in self.call("get", "session")["workspaces"]}
            self.assertEqual(workspaces.get(self.west.pk), role if active else None)
            self.assertEqual(workspaces[self.workspace.pk], "ops")
            self.call("get", "customers", status=200 if active else 403)
            self.call("get", "charges", status=200 if role == "sales" else 403)
            if role == "viewer":
                save(self.west, 403)
            elif role == "ops":
                save(self.west, 409)
            else:
                self.assertEqual(save(self.west, 201), created[self.west.pk])
            self.assertEqual(save(self.workspace, 201), created[self.workspace.pk])
            self.move(self.remote)
            self.call("get", "customers", status=403)
        self.assertEqual(Customer.objects.filter(name="Together").count(), 2)
