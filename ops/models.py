# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower

from .movement import EQUIPMENT, Basis, Category, Direction, Mode
from .regions import currencies


class Workspace(models.Model):
    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="units"
    )
    entity_type = models.CharField(max_length=12, default="company")
    code = models.CharField(max_length=24, blank=True)
    country = models.CharField(max_length=2, default="CN")
    time_zone = models.CharField(max_length=64, default="Asia/Shanghai")
    base_currency = models.CharField(max_length=3, default="CNY")
    language = models.CharField(
        max_length=2, choices=[("zh", "简体中文"), ("en", "English")], blank=True
    )
    tax_number = models.CharField(max_length=90, blank=True)
    address = models.CharField(max_length=400, blank=True)
    version = models.PositiveIntegerField(default=1)
    training = models.BooleanField(default=False)
    ai_enabled = models.BooleanField(default=False)
    payment_review = models.BooleanField(default=False)
    fee_policy = models.CharField(
        max_length=5,
        default="warn",
        choices=[("warn", "提醒"), ("ar", "核对应收"), ("both", "核对收付")],
    )
    extensions = models.JSONField(default=list, blank=True)
    retained_extensions = models.JSONField(default=list, blank=True)
    sequence = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["parent", "code"], condition=~models.Q(code=""), name="office_unique_code"
            )
        ]


class Role(models.TextChoices):
    ADMIN = "admin", "管理员"
    MANAGER = "manager", "主管"
    OPS = "ops", "操作"
    SALES = "sales", "销售"
    FINANCE = "finance", "财务"
    VIEWER = "viewer", "只读"
    PRICING = "pricing", "定价"
    SERVICE = "service", "客服"
    CUSTOMS = "customs", "关务"
    WAREHOUSE = "warehouse", "仓储"
    COUNTER = "counter", "盘点员"
    HANDLER = "handler", "搬运员"
    GATE = "gate", "门岗"
    DRIVER = "driver", "司机"
    DISPATCH = "dispatch", "运输调度"
    ACCOUNTANT = "accountant", "会计"
    AUDITOR = "auditor", "审计"
    HR = "hr", "人事"


class Membership(models.Model):
    version = models.PositiveIntegerField(default=1)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=12, choices=Role)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace", "user"], name="workspace_user")]


class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class Audit(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=60)
    resource = models.CharField(max_length=40)
    target = models.PositiveBigIntegerField()
    label = models.CharField(max_length=240)
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["workspace", "-id"]),
            models.Index(fields=["workspace", "resource", "target"]),
            models.Index(fields=["workspace", "action", "created_at"], name="audit_action_date"),
        ]


class Receipt(models.Model):
    """One response per user-supplied request key. Scope includes the workspace."""

    membership = models.ForeignKey(Membership, on_delete=models.CASCADE)
    key = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    response = models.JSONField()
    status = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["membership", "key"], name="once_per_key")]


class Record(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Numbered(Record):
    number = models.CharField(max_length=22, editable=False)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=["workspace", "number"], name="%(class)s_number")
        ]


class Invitation(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    role = models.CharField(max_length=12, choices=Role)
    digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)


CURRENCIES = currencies()
PORT = RegexValidator(r"^[A-Z]{2}[A-Z2-9]{3}$", "请填写 5 位地点代码，如 CNSHA。")


def client_role():
    return ["customer"]


class Customer(Numbered):
    directory_terms = models.TextField(blank=True, editable=False)
    local_name = models.CharField(max_length=160, blank=True)
    aliases = models.JSONField(default=list, blank=True)
    relations = models.JSONField(default=client_role)
    segments = models.JSONField(default=list, blank=True)
    country = models.CharField(max_length=2, blank=True)
    registration = models.CharField(max_length=90, blank=True)
    locale = models.CharField(max_length=12, blank=True)
    phone_country = models.CharField(max_length=2, blank=True)
    international = models.CharField(max_length=48, blank=True, editable=False)
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="subsidiaries"
    )
    duplicate_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="duplicates",
    )
    name = models.CharField(max_length=160)
    contact = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=48, blank=True)
    address = models.CharField(max_length=300, blank=True)
    terms_days = models.PositiveSmallIntegerField(default=30, validators=[MaxValueValidator(365)])
    notes = models.TextField(max_length=2000, blank=True)
    active = models.BooleanField(default=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            models.UniqueConstraint(Lower("name"), "workspace", name="customer_name"),
            models.CheckConstraint(
                condition=models.Q(duplicate_of=None) | models.Q(active=False),
                name="duplicates_inactive",
            ),
            models.CheckConstraint(
                condition=~models.Q(duplicate_of=models.F("pk")) & ~models.Q(parent=models.F("pk")),
                name="org_no_self",
            ),
        ]


class Enquiry(Numbered):
    portal = models.ForeignKey(
        "ClientAccess", on_delete=models.PROTECT, null=True, related_name="enquiries"
    )
    client_price = models.ForeignKey(
        "ClientRate", on_delete=models.PROTECT, null=True, related_name="enquiries"
    )
    edition = models.PositiveIntegerField(default=0, editable=False)
    subject = models.CharField(max_length=250)
    sender = models.EmailField(blank=True)
    body = models.TextField(max_length=60000)
    fields = models.JSONField(default=dict)
    state = models.CharField(max_length=16, default="new")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, null=True, blank=True)
    source_hash = models.CharField(max_length=64)
    source_name = models.CharField(max_length=200, blank=True)
    original = models.BinaryField(null=True)
    candidates = models.JSONField(default=dict)
    reviewed_by = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True)
    reviewed_at = models.DateTimeField(null=True)
    recalled = models.JSONField(default=dict, blank=True)

    class Meta(Numbered.Meta):
        indexes = [models.Index(fields=["workspace", "customer", "-reviewed_at"])]
        constraints = [
            *Numbered.Meta.constraints,
            models.UniqueConstraint(fields=["workspace", "source_hash"], name="unique_enquiry"),
        ]


class EnquiryReuse(Record):
    """An independent setting. Changing future suggestions must not revise a signed quote."""

    enquiry = models.OneToOneField(Enquiry, on_delete=models.PROTECT, related_name="reuse")
    disabled = models.JSONField(default=list)
    reason = models.CharField(max_length=300)
    changed_by = models.ForeignKey(Membership, on_delete=models.PROTECT)


class Lane(Numbered):
    mode = models.CharField(max_length=12, choices=Mode, default=Mode.OCEAN)
    direction = models.CharField(max_length=12, choices=Direction, default=Direction.EXPORT)
    origin = models.CharField(max_length=5, validators=[PORT])
    destination = models.CharField(max_length=5, validators=[PORT])

    class Meta(Numbered.Meta):
        abstract = True


class Pricing(Lane):
    directory = models.JSONField(default=dict, blank=True, editable=False)
    category = models.CharField(max_length=16, choices=Category, default=Category.GENERAL)
    basis = models.CharField(max_length=12, choices=Basis, default=Basis.UNIT)
    divisor = models.PositiveIntegerField(
        default=6000, validators=[MinValueValidator(1), MaxValueValidator(1000000)]
    )
    increment = models.DecimalField(
        max_digits=7,
        decimal_places=3,
        default=Decimal("1"),
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    breaks = models.JSONField(default=list, blank=True)
    minimum_buy = models.DecimalField(
        max_digits=13, decimal_places=3, default=0, validators=[MinValueValidator(0)]
    )
    minimum_sell = models.DecimalField(
        max_digits=13, decimal_places=3, default=0, validators=[MinValueValidator(0)]
    )
    equipment = models.CharField(max_length=8, choices=EQUIPMENT)
    carrier = models.CharField(max_length=100)
    currency = models.CharField(max_length=3, choices=currencies)
    buy = models.DecimalField(max_digits=13, decimal_places=3, validators=[MinValueValidator(0)])
    sell = models.DecimalField(max_digits=13, decimal_places=3, validators=[MinValueValidator(0)])
    valid_until = models.DateField()
    notes = models.TextField(max_length=3000, blank=True)

    class Meta(Lane.Meta):
        abstract = True


class Rate(Pricing):
    valid_from = models.DateField()
    transit_days = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(365)]
    )
    active = models.BooleanField(default=True)


class RateFile(Record):
    """A confirmed office import. Drafts never store the original."""

    batch = models.OneToOneField(Audit, on_delete=models.PROTECT, related_name="rate_file")
    filename = models.CharField(max_length=255)
    checksum = models.CharField(max_length=64)
    original = models.BinaryField()
    header_hash = models.CharField(max_length=64)
    layout = models.JSONField()
    trial = models.JSONField(default=dict)
    count = models.PositiveIntegerField()

    class Meta:
        indexes = [models.Index(fields=["workspace", "header_hash", "-id"])]


class RateSource(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.PROTECT)
    source = models.ForeignKey(RateFile, on_delete=models.PROTECT, related_name="lines")
    rate = models.OneToOneField(Rate, on_delete=models.PROTECT, related_name="imported_from")
    row = models.PositiveIntegerField()
    details = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "row"], name="one_rate_per_file_row")
        ]


class Quote(Pricing):
    timing = models.JSONField(default=dict, blank=True, editable=False)
    estimated_on = models.DateField(null=True, blank=True)
    customer_terms = models.TextField(max_length=1500, blank=True)
    predecessor = models.OneToOneField(
        "self", on_delete=models.PROTECT, related_name="successor", null=True, editable=False
    )
    enquiry_edition = models.PositiveIntegerField(default=0, editable=False)

    @property
    def source_changed(self):
        return bool(self.enquiry_id and self.enquiry_edition != self.enquiry.edition)

    precisions = models.JSONField(default=dict, blank=True)
    contract_snapshot = models.JSONField(default=dict, blank=True)
    weight = models.DecimalField(
        max_digits=13, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    volume = models.DecimalField(
        max_digits=11, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    surcharges = models.JSONField(default=list, blank=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    customer_snapshot = models.JSONField(default=dict)
    cargo_snapshot = models.JSONField(default=dict)
    rate = models.ForeignKey(Rate, on_delete=models.PROTECT, null=True, blank=True)
    enquiry = models.ForeignKey(
        Enquiry, on_delete=models.PROTECT, null=True, blank=True, related_name="quotes"
    )
    quantity = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(999)]
    )
    goods = models.CharField(max_length=200, blank=True)
    ready_on = models.DateField(null=True, blank=True)
    state = models.CharField(max_length=16, default="draft")
    approval_note = models.CharField(max_length=500, blank=True)
    approved_by = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True)
    approved_at = models.DateTimeField(null=True)
    acceptance = models.CharField(max_length=300, blank=True)
    accepted_at = models.DateTimeField(null=True)


class Consol(Lane):
    directory = models.JSONField(default=dict, blank=True, editable=False)
    carrier = models.CharField(max_length=100)
    vessel = models.CharField(max_length=100)
    voyage = models.CharField(max_length=40)
    mbl = models.CharField(max_length=48, blank=True)
    etd = models.DateField()
    eta = models.DateField()
    cutoff = models.DateField(null=True, blank=True)
    notes = models.TextField(max_length=1000, blank=True)

    class Meta(Lane.Meta):
        constraints = [
            *Lane.Meta.constraints,
            models.UniqueConstraint(
                fields=["workspace", "mbl"], condition=~models.Q(mbl=""), name="mbl_per_workspace"
            ),
        ]


class Stage(models.TextChoices):
    DRAFT = "draft", "待订舱"
    BOOKED = "booked", "已订舱"
    LOADED = "loaded", "已装箱"
    CLEARED = "cleared", "已放行"
    DEPARTED = "departed", "运输中"
    ARRIVED = "arrived", "已到港"
    RELEASED = "released", "目的地已放行"
    DELIVERED = "delivered", "已签收"
    CLOSED = "closed", "已结案"
    UNDELIVERED = "undelivered", "未交付结案"
    CANCELLED = "cancelled", "已取消"

    @classmethod
    def terminal(cls):
        return cls.CLOSED, cls.UNDELIVERED, cls.CANCELLED

    @classmethod
    def concluded(cls):
        return cls.CLOSED, cls.UNDELIVERED


class Shipment(Lane):
    directory = models.JSONField(default=dict, blank=True, editable=False)
    direct = models.BooleanField(default=False)
    category = models.CharField(max_length=16, choices=Category, default=Category.GENERAL)
    quote = models.OneToOneField(
        Quote, on_delete=models.PROTECT, null=True, blank=True, related_name="shipment"
    )
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="shipments")
    customer_name = models.CharField(max_length=160)
    consol = models.ForeignKey(
        Consol, on_delete=models.PROTECT, null=True, blank=True, related_name="shipments"
    )
    owner = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True, blank=True)
    stage = models.CharField(max_length=16, choices=Stage.choices, default=Stage.DRAFT)
    hbl = models.CharField(max_length=48, blank=True)
    reference = models.CharField(max_length=120, blank=True)
    booking = models.CharField(max_length=80, blank=True)
    shipper = models.CharField(max_length=180, blank=True)
    consignee = models.CharField(max_length=180, blank=True)
    goods = models.CharField(max_length=200, blank=True)
    equipment = models.CharField(max_length=8, choices=EQUIPMENT)
    quantity = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(999)]
    )
    packages = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    weight = models.DecimalField(
        max_digits=13, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    volume = models.DecimalField(
        max_digits=11, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    ready_on = models.DateField(null=True, blank=True)
    accepted_due = models.DateField(null=True, blank=True, editable=False)
    requested_on = models.DateField(null=True, blank=True, editable=False)
    incoterm = models.CharField(
        max_length=3,
        blank=True,
        choices=[(t, t) for t in "EXW FCA FAS FOB CFR CIF CPT CIP DAP DPU DDP".split()],
    )
    notes = models.TextField(max_length=4000, blank=True)

    class Meta(Lane.Meta):
        constraints = [
            *Lane.Meta.constraints,
            models.UniqueConstraint(
                fields=["workspace", "hbl"], condition=~models.Q(hbl=""), name="hbl_per_workspace"
            ),
        ]
        indexes = [
            models.Index(fields=["workspace", "stage"]),
            models.Index(fields=["workspace", "-updated_at"]),
        ]


class Milestone(Record):
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, related_name="milestones")
    stage = models.CharField(max_length=16, choices=Stage.choices)
    evidence = models.CharField(max_length=400)
    occurred_on = models.DateField()
    actor = models.ForeignKey(Membership, on_delete=models.PROTECT)


class Container(Record):
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, related_name="containers")
    code = models.CharField(
        max_length=11, validators=[RegexValidator(r"^[A-Z]{3}U[0-9]{7}$", "格式示例 MSCU1234567")]
    )
    seal = models.CharField(max_length=40, blank=True)
    returned = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "code"],
                condition=models.Q(returned=False),
                name="unique_assigned_box",
            )
        ]


class Charge(Numbered):
    directory = models.JSONField(default=dict, blank=True, editable=False)
    pass_through = models.BooleanField(default=False, editable=False)
    shipment = models.ForeignKey(
        Shipment, on_delete=models.PROTECT, related_name="charges", null=True
    )
    service_customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, related_name="services", editable=False
    )
    direction = models.CharField(max_length=2, choices=[("AR", "应收"), ("AP", "应付")])
    item = models.CharField(max_length=100)
    party = models.CharField(max_length=160)
    currency = models.CharField(max_length=3, choices=currencies)
    amount = models.DecimalField(
        max_digits=17, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))]
    )
    state = models.CharField(max_length=12, default="estimated")
    invoice = models.CharField(max_length=100, blank=True)
    due_on = models.DateField(null=True, blank=True)
    void_reason = models.CharField(max_length=300, blank=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="positive_charge"),
            models.CheckConstraint(
                condition=models.Q(shipment__isnull=False, service_customer__isnull=True)
                | models.Q(shipment__isnull=True, service_customer__isnull=False),
                name="one_cost_object",
            ),
        ]


class Remittance(Numbered):
    party = models.CharField(max_length=160)
    direction = models.CharField(max_length=2, choices=[("AR", "应收"), ("AP", "应付")])
    currency = models.CharField(max_length=3, choices=currencies)
    paid_on = models.DateField()
    amount = models.DecimalField(max_digits=19, decimal_places=3)
    reference = models.CharField(max_length=100)
    actor = models.ForeignKey(Membership, on_delete=models.PROTECT)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="positive_receipt_amount"
            ),
            models.UniqueConstraint(
                fields=["workspace", "direction", "currency", "party", "reference"],
                name="unique_bank_reference",
            ),
        ]


class Payment(Record):
    remittance = models.ForeignKey(
        Remittance, related_name="allocations", on_delete=models.PROTECT, null=True
    )

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=17, decimal_places=3)
    reference = models.CharField(max_length=100)
    paid_on = models.DateField()
    reversed_reason = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(Membership, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["charge", "reference"], name="unique_payment_reference"
            ),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="positive_payment"),
        ]


class Task(Numbered):
    team = models.ForeignKey(
        "DeskTeam", on_delete=models.PROTECT, null=True, blank=True, related_name="tasks"
    )
    target_at = models.DateTimeField(null=True, blank=True)
    shipment = models.ForeignKey(
        Shipment, on_delete=models.PROTECT, null=True, blank=True, related_name="tasks"
    )
    title = models.CharField(max_length=150)
    notes = models.TextField(max_length=1000, blank=True)
    owner = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True, blank=True)
    due_on = models.DateField()
    priority = models.CharField(
        max_length=10, default="normal", choices=[("high", "紧急"), ("normal", "普通")]
    )
    completed_at = models.DateTimeField(null=True)
    resolution = models.CharField(max_length=300, blank=True)
    source = models.CharField(max_length=50, blank=True)
    work_link = models.CharField(max_length=140, blank=True)
    managed = models.BooleanField(default=False)
    customer_draft = models.JSONField(default=dict, blank=True)

    class Meta(Numbered.Meta):
        indexes = [
            models.Index(
                fields=["workspace", "source", "work_link", "completed_at"],
                name="task_action_lookup",
            )
        ]


class Document(Numbered):
    loadsheet = models.JSONField(default=dict, blank=True, editable=False)
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, related_name="documents")
    kind = models.CharField(
        max_length=20,
        choices=[
            (k, k) for k in ["invoice", "packing", "hbl", "mbl", "booking", "si", "pod", "other"]
        ],
    )
    filename = models.CharField(max_length=200)
    mime = models.CharField(max_length=80)
    checksum = models.CharField(max_length=64)
    data = models.BinaryField()
    text = models.TextField(blank=True)
    fields = models.JSONField(default=dict)
    method = models.CharField(max_length=16, default="local")
    archived_reason = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True)

    class Meta(Numbered.Meta):
        constraints = [
            *Numbered.Meta.constraints,
            models.UniqueConstraint(
                fields=["shipment", "kind", "checksum"],
                condition=models.Q(archived_reason=""),
                name="active_document",
            ),
        ]


class Rule(Record):
    team = models.ForeignKey(
        "DeskTeam", on_delete=models.PROTECT, null=True, blank=True, related_name="rules"
    )
    auto_assign = models.BooleanField(default=False)
    title = models.CharField(max_length=150)
    stage = models.CharField(
        max_length=16,
        choices=[(s.value, s.label) for s in Stage if s not in Stage.terminal()],
    )
    offset_days = models.SmallIntegerField(
        default=0, validators=[MinValueValidator(-90), MaxValueValidator(365)]
    )
    owner = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True, blank=True)
    active = models.BooleanField(default=True)


class EnquiryReply(Record):
    enquiry = models.ForeignKey(Enquiry, on_delete=models.PROTECT, related_name="replies")
    edition = models.PositiveIntegerField()
    subject = models.CharField(max_length=250)
    sender = models.EmailField(blank=True)
    body = models.TextField(max_length=60000)
    source_hash = models.CharField(max_length=64)
    source_name = models.CharField(max_length=200, blank=True)
    original = models.BinaryField(null=True)
    evidence = models.CharField(max_length=300)
    received_by = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True)
    portal = models.ForeignKey(
        "ClientAccess", on_delete=models.PROTECT, null=True, related_name="replies"
    )
    previous = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(received_by=None, portal__isnull=False)
                | models.Q(received_by__isnull=False, portal=None),
                name="enquiry_reply_sender",
            ),
            models.UniqueConstraint(fields=["enquiry", "edition"], name="enquiry_reply_order"),
            models.UniqueConstraint(fields=["enquiry", "source_hash"], name="unique_enquiry_reply"),
        ]


class Attachment(Record):
    loadsheet = models.JSONField(default=dict, blank=True, editable=False)
    reply = models.ForeignKey(
        EnquiryReply, on_delete=models.PROTECT, related_name="attachments", null=True
    )
    replaced_by = models.ForeignKey(
        EnquiryReply, on_delete=models.PROTECT, related_name="replaces", null=True
    )
    enquiry = models.ForeignKey(Enquiry, on_delete=models.PROTECT, related_name="attachments")
    filename = models.CharField(max_length=200)
    mime = models.CharField(max_length=80)
    data = models.BinaryField()
    checksum = models.CharField(max_length=64)
    text = models.TextField(blank=True)
    kind = models.CharField(max_length=20, default="other")


class Location(Record):
    code = models.CharField(max_length=5, validators=[PORT])
    country = models.CharField(max_length=2)
    zh = models.CharField(max_length=110)
    en = models.CharField(max_length=110)
    kind = models.CharField(
        max_length=15,
        choices=[
            (k, k)
            for k in (
                "port",
                "airport",
                "rail",
                "depot",
                "road",
                "inland",
                "warehouse",
                "terminal",
                "other",
            )
        ],
    )
    time_zone = models.CharField(max_length=64)
    lon = models.DecimalField(
        max_digits=9, decimal_places=6, validators=[MinValueValidator(-180), MaxValueValidator(180)]
    )
    lat = models.DecimalField(
        max_digits=8, decimal_places=6, validators=[MinValueValidator(-90), MaxValueValidator(90)]
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "code"], name="workspace_location")
        ]


class CargoLine(Record):
    origin_document = models.ForeignKey(
        Document, null=True, editable=False, on_delete=models.PROTECT, related_name="imported_lines"
    )
    origin_row = models.PositiveIntegerField(null=True, editable=False)
    planned_unit = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(999)]
    )
    net = models.DecimalField(
        max_digits=13,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    marks = models.CharField(max_length=110, blank=True)
    directory = models.JSONField(default=dict, blank=True, editable=False)
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, related_name="cargo_lines")
    goods = models.CharField(max_length=200)
    category = models.CharField(max_length=16, choices=Category, default=Category.GENERAL)
    sku = models.CharField(max_length=80, blank=True)
    hs_code = models.CharField(
        max_length=16,
        blank=True,
        validators=[RegexValidator(r"^[A-Z0-9.-]{4,16}$", "请核对归类资料。")],
    )
    country = models.CharField(max_length=2)
    packages = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    package_type = models.CharField(max_length=24)
    weight = models.DecimalField(
        max_digits=13, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))]
    )
    volume = models.DecimalField(
        max_digits=11, decimal_places=3, validators=[MinValueValidator(0)], blank=True
    )
    length_cm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    width_cm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    height_cm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    lot = models.CharField(max_length=80, blank=True)
    serial = models.CharField(max_length=120, blank=True)
    currency = models.CharField(max_length=3, choices=currencies, blank=True)
    value = models.DecimalField(
        max_digits=16, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    temp_min = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temp_max = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    clearance_ref = models.CharField(max_length=180, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    void_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(net__isnull=True)
                | (models.Q(net__gt=0) & models.Q(net__lte=models.F("weight"))),
                name="line_net_mass_within_gross",
            ),
            models.CheckConstraint(
                condition=models.Q(origin_document__isnull=True, origin_row__isnull=True)
                | models.Q(
                    origin_document__isnull=False, origin_row__isnull=False, origin_row__gt=0
                ),
                name="line_origin_has_both_keys",
            ),
        ]


class Leg(Record):
    directory = models.JSONField(default=dict, blank=True, editable=False)
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, related_name="legs")
    sequence = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    mode = models.CharField(max_length=12, choices=Mode)
    carrier = models.CharField(max_length=100)
    service = models.CharField(max_length=120)
    reference = models.CharField(max_length=120, blank=True)
    origin = models.CharField(max_length=5, validators=[PORT])
    destination = models.CharField(max_length=5, validators=[PORT])
    depart_at = models.DateTimeField()
    arrive_at = models.DateTimeField()
    departed_at = models.DateTimeField(null=True)
    arrived_at = models.DateTimeField(null=True)
    dispatch_evidence = models.CharField(max_length=300, blank=True)
    arrival_evidence = models.CharField(max_length=300, blank=True)
    departed_by = models.ForeignKey(
        Membership, on_delete=models.PROTECT, null=True, related_name="+"
    )
    arrived_by = models.ForeignKey(
        Membership, on_delete=models.PROTECT, null=True, related_name="+"
    )
    void_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["shipment", "sequence"],
                condition=models.Q(void_reason=""),
                name="active_leg_position",
            )
        ]
        ordering = ["sequence", "id"]


class PlanAssignment(Record):
    """A named, revocable right to act on a single pending plan."""

    plan = models.ForeignKey("Brief", on_delete=models.PROTECT, related_name="assignments")
    sender = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="+")
    recipient = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="+")
    role = models.CharField(max_length=12, choices=Role)
    purpose = models.CharField(max_length=12)
    due_on = models.DateField()
    note = models.CharField(max_length=600)
    state = models.CharField(max_length=12, default="open")
    answered = models.DateTimeField(null=True)
    responder = models.ForeignKey(Membership, on_delete=models.PROTECT, null=True, related_name="+")
    reason = models.CharField(max_length=600, blank=True)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["plan"], condition=models.Q(state="open"), name="one_open_assignment"
            ),
            models.CheckConstraint(
                condition=~models.Q(sender=models.F("recipient")),
                name="assignment_separate_members",
            ),
        ]
        indexes = [models.Index(fields=["workspace", "recipient", "state", "due_on"])]


class DecisionReview(Record):
    """A manager's assessment tied to the observed evidence at review time."""

    plan = models.ForeignKey("Brief", on_delete=models.PROTECT, related_name="assessments")
    reviewer = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="+")
    verdict = models.CharField(max_length=16)
    reason = models.CharField(max_length=16)
    comment = models.CharField(max_length=600)
    evidence = models.JSONField()
    digest = models.CharField(max_length=64)

    class Meta:
        ordering = ["-pk"]
        indexes = [models.Index(fields=["workspace", "plan", "-id"])]


class Brief(Numbered):
    """A versioned, human-readable decision with source data and a reversible local result."""

    run = models.OneToOneField(
        "ops.ReceivableRun", on_delete=models.PROTECT, null=True, related_name="originating_brief"
    )
    bill = models.ForeignKey(
        "ops.FreightBill", on_delete=models.PROTECT, null=True, related_name="proposals"
    )
    payout = models.OneToOneField(
        "ops.FundsOrder", on_delete=models.PROTECT, null=True, related_name="originating_brief"
    )
    collection = models.OneToOneField(
        "ops.CollectionAction",
        on_delete=models.PROTECT,
        null=True,
        related_name="originating_brief",
    )
    reuse_preference = models.BooleanField(default=True)
    kind = models.CharField(max_length=30)
    state = models.CharField(max_length=20, default="review")
    actor = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="briefs")
    priced = models.BooleanField(default=False)
    previous = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, related_name="replacement"
    )
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, null=True)
    enquiry = models.ForeignKey(Enquiry, on_delete=models.PROTECT, null=True)
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, null=True)
    title = models.CharField(max_length=240)
    instruction = models.TextField(max_length=12000, blank=True)
    inputs = models.JSONField(default=dict)
    brief = models.JSONField(default=dict)
    signature = models.CharField(max_length=64)
    action = models.CharField(max_length=80, blank=True)
    selected_by = models.ForeignKey(
        Membership, on_delete=models.PROTECT, null=True, related_name="decisions"
    )
    selected_at = models.DateTimeField(null=True)
    rationale = models.CharField(max_length=600, blank=True)
    quote = models.OneToOneField(
        Quote, on_delete=models.PROTECT, null=True, related_name="originating_brief"
    )
    task = models.OneToOneField(
        Task, on_delete=models.PROTECT, null=True, related_name="originating_brief"
    )
    outcome = models.CharField(max_length=16, blank=True)
    feedback = models.CharField(max_length=600, blank=True)
    settled_by = models.ForeignKey(
        Membership, on_delete=models.PROTECT, null=True, related_name="+"
    )
    settled_at = models.DateTimeField(null=True)

    class Meta(Numbered.Meta):
        indexes = [
            models.Index(fields=["workspace", "kind", "state", "-id"]),
            models.Index(fields=["workspace", "customer", "-id"]),
        ]


class InstanceEvent(models.Model):
    """Deployment-wide service transitions. Never part of a single office export."""

    state = models.CharField(max_length=12)
    ticket = models.UUIDField()
    evidence = models.CharField(max_length=300)
    basis = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=("paused", "sealed", "active")),
                name="instance_known_state",
            )
        ]
