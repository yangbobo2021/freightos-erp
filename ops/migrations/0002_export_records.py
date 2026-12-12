# SPDX-FileCopyrightText: 2026 yangbobo2021
import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ops", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Charge",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                (
                    "direction",
                    models.CharField(
                        choices=[("AR", "应收"), ("AP", "应付")], max_length=2
                    ),
                ),
                ("item", models.CharField(max_length=100)),
                ("party", models.CharField(max_length=160)),
                (
                    "currency",
                    models.CharField(
                        choices=[
                            ("USD", "USD"),
                            ("CNY", "CNY"),
                            ("EUR", "EUR"),
                            ("GBP", "GBP"),
                            ("HKD", "HKD"),
                            ("SGD", "SGD"),
                            ("AUD", "AUD"),
                            ("CAD", "CAD"),
                            ("CHF", "CHF"),
                            ("AED", "AED"),
                        ],
                        max_length=3,
                    ),
                ),
                (
                    "amount",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=16,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("0.01"))
                        ],
                    ),
                ),
                ("state", models.CharField(default="estimated", max_length=12)),
                ("invoice", models.CharField(blank=True, max_length=100)),
                ("due_on", models.DateField(blank=True, null=True)),
                ("void_reason", models.CharField(blank=True, max_length=300)),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Consol",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                (
                    "origin",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                (
                    "destination",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                ("carrier", models.CharField(max_length=100)),
                ("vessel", models.CharField(max_length=100)),
                ("voyage", models.CharField(max_length=40)),
                ("mbl", models.CharField(blank=True, max_length=48)),
                ("etd", models.DateField()),
                ("eta", models.DateField()),
                ("cutoff", models.DateField(blank=True, null=True)),
                ("notes", models.TextField(blank=True, max_length=1000)),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Customer",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                ("name", models.CharField(max_length=160)),
                ("contact", models.CharField(blank=True, max_length=80)),
                ("email", models.EmailField(blank=True, max_length=254)),
                ("phone", models.CharField(blank=True, max_length=48)),
                ("address", models.CharField(blank=True, max_length=300)),
                (
                    "terms_days",
                    models.PositiveSmallIntegerField(
                        default=30,
                        validators=[django.core.validators.MaxValueValidator(365)],
                    ),
                ),
                ("notes", models.TextField(blank=True, max_length=2000)),
                ("active", models.BooleanField(default=True)),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Enquiry",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                ("subject", models.CharField(max_length=250)),
                ("sender", models.EmailField(blank=True, max_length=254)),
                ("body", models.TextField(max_length=60000)),
                ("fields", models.JSONField(default=dict)),
                ("state", models.CharField(default="new", max_length=16)),
                ("source_hash", models.CharField(max_length=64)),
                (
                    "customer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="ops.customer",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Payment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=16)),
                ("reference", models.CharField(max_length=100)),
                ("paid_on", models.DateField()),
                ("reversed_reason", models.CharField(blank=True, max_length=300)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.membership"
                    ),
                ),
                (
                    "charge",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="payments",
                        to="ops.charge",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="Rate",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                (
                    "origin",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                (
                    "destination",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                (
                    "equipment",
                    models.CharField(
                        choices=[
                            ("20GP", "20GP"),
                            ("40GP", "40GP"),
                            ("40HQ", "40HQ"),
                            ("45HQ", "45HQ"),
                            ("20RF", "20RF"),
                            ("40RF", "40RF"),
                        ],
                        max_length=8,
                    ),
                ),
                ("carrier", models.CharField(max_length=100)),
                (
                    "currency",
                    models.CharField(
                        choices=[
                            ("USD", "USD"),
                            ("CNY", "CNY"),
                            ("EUR", "EUR"),
                            ("GBP", "GBP"),
                            ("HKD", "HKD"),
                            ("SGD", "SGD"),
                            ("AUD", "AUD"),
                            ("CAD", "CAD"),
                            ("CHF", "CHF"),
                            ("AED", "AED"),
                        ],
                        max_length=3,
                    ),
                ),
                (
                    "buy",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=12,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "sell",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=12,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                ("valid_until", models.DateField()),
                ("notes", models.TextField(blank=True, max_length=3000)),
                ("valid_from", models.DateField()),
                (
                    "transit_days",
                    models.PositiveSmallIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(365),
                        ]
                    ),
                ),
                ("active", models.BooleanField(default=True)),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Quote",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                (
                    "origin",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                (
                    "destination",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                (
                    "equipment",
                    models.CharField(
                        choices=[
                            ("20GP", "20GP"),
                            ("40GP", "40GP"),
                            ("40HQ", "40HQ"),
                            ("45HQ", "45HQ"),
                            ("20RF", "20RF"),
                            ("40RF", "40RF"),
                        ],
                        max_length=8,
                    ),
                ),
                ("carrier", models.CharField(max_length=100)),
                (
                    "currency",
                    models.CharField(
                        choices=[
                            ("USD", "USD"),
                            ("CNY", "CNY"),
                            ("EUR", "EUR"),
                            ("GBP", "GBP"),
                            ("HKD", "HKD"),
                            ("SGD", "SGD"),
                            ("AUD", "AUD"),
                            ("CAD", "CAD"),
                            ("CHF", "CHF"),
                            ("AED", "AED"),
                        ],
                        max_length=3,
                    ),
                ),
                (
                    "buy",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=12,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "sell",
                    models.DecimalField(
                        decimal_places=2,
                        max_digits=12,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                ("valid_until", models.DateField()),
                ("notes", models.TextField(blank=True, max_length=3000)),
                ("customer_snapshot", models.JSONField(default=dict)),
                (
                    "quantity",
                    models.PositiveSmallIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(999),
                        ]
                    ),
                ),
                ("goods", models.CharField(blank=True, max_length=200)),
                ("ready_on", models.DateField(blank=True, null=True)),
                ("state", models.CharField(default="draft", max_length=16)),
                ("approval_note", models.CharField(blank=True, max_length=500)),
                ("approved_at", models.DateTimeField(null=True)),
                ("acceptance", models.CharField(blank=True, max_length=300)),
                ("accepted_at", models.DateTimeField(null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="ops.membership",
                    ),
                ),
                (
                    "customer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.customer"
                    ),
                ),
                (
                    "enquiry",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="quotes",
                        to="ops.enquiry",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
                (
                    "rate",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="ops.rate",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Shipment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                (
                    "origin",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                (
                    "destination",
                    models.CharField(
                        max_length=5,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{2}[A-Z2-9]{3}$",
                                "请填写 5 位港口代码，如 CNSHA。",
                            )
                        ],
                    ),
                ),
                ("customer_name", models.CharField(max_length=160)),
                (
                    "stage",
                    models.CharField(
                        choices=[
                            ("draft", "待订舱"),
                            ("booked", "已订舱"),
                            ("loaded", "已装箱"),
                            ("cleared", "已放行"),
                            ("departed", "运输中"),
                            ("arrived", "已到港"),
                            ("delivered", "已签收"),
                            ("closed", "已结案"),
                            ("cancelled", "已取消"),
                        ],
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("hbl", models.CharField(blank=True, max_length=48)),
                ("reference", models.CharField(blank=True, max_length=120)),
                ("booking", models.CharField(blank=True, max_length=80)),
                ("shipper", models.CharField(blank=True, max_length=180)),
                ("consignee", models.CharField(blank=True, max_length=180)),
                ("goods", models.CharField(blank=True, max_length=200)),
                (
                    "equipment",
                    models.CharField(
                        choices=[
                            ("20GP", "20GP"),
                            ("40GP", "40GP"),
                            ("40HQ", "40HQ"),
                            ("45HQ", "45HQ"),
                            ("20RF", "20RF"),
                            ("40RF", "40RF"),
                        ],
                        max_length=8,
                    ),
                ),
                (
                    "quantity",
                    models.PositiveSmallIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(999),
                        ]
                    ),
                ),
                (
                    "packages",
                    models.PositiveIntegerField(
                        blank=True,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(1)],
                    ),
                ),
                (
                    "weight",
                    models.DecimalField(
                        blank=True,
                        decimal_places=3,
                        max_digits=13,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                (
                    "volume",
                    models.DecimalField(
                        blank=True,
                        decimal_places=3,
                        max_digits=11,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(0)],
                    ),
                ),
                ("ready_on", models.DateField(blank=True, null=True)),
                (
                    "incoterm",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("EXW", "EXW"),
                            ("FCA", "FCA"),
                            ("FAS", "FAS"),
                            ("FOB", "FOB"),
                            ("CFR", "CFR"),
                            ("CIF", "CIF"),
                            ("CPT", "CPT"),
                            ("CIP", "CIP"),
                            ("DAP", "DAP"),
                            ("DPU", "DPU"),
                            ("DDP", "DDP"),
                        ],
                        max_length=3,
                    ),
                ),
                ("notes", models.TextField(blank=True, max_length=4000)),
                (
                    "consol",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shipments",
                        to="ops.consol",
                    ),
                ),
                (
                    "customer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shipments",
                        to="ops.customer",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="ops.membership",
                    ),
                ),
                (
                    "quote",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shipment",
                        to="ops.quote",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Milestone",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "stage",
                    models.CharField(
                        choices=[
                            ("draft", "待订舱"),
                            ("booked", "已订舱"),
                            ("loaded", "已装箱"),
                            ("cleared", "已放行"),
                            ("departed", "运输中"),
                            ("arrived", "已到港"),
                            ("delivered", "已签收"),
                            ("closed", "已结案"),
                            ("cancelled", "已取消"),
                        ],
                        max_length=16,
                    ),
                ),
                ("evidence", models.CharField(max_length=400)),
                ("occurred_on", models.DateField()),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.membership"
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
                (
                    "shipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="milestones",
                        to="ops.shipment",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Document",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("invoice", "invoice"),
                            ("packing", "packing"),
                            ("hbl", "hbl"),
                            ("mbl", "mbl"),
                            ("booking", "booking"),
                            ("si", "si"),
                            ("pod", "pod"),
                            ("other", "other"),
                        ],
                        max_length=20,
                    ),
                ),
                ("filename", models.CharField(max_length=200)),
                ("mime", models.CharField(max_length=80)),
                ("checksum", models.CharField(max_length=64)),
                ("data", models.BinaryField()),
                ("text", models.TextField(blank=True)),
                ("fields", models.JSONField(default=dict)),
                ("method", models.CharField(default="local", max_length=16)),
                ("archived_reason", models.CharField(blank=True, max_length=300)),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="ops.membership",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
                (
                    "shipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="documents",
                        to="ops.shipment",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="Container",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "code",
                    models.CharField(
                        max_length=11,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[A-Z]{3}U[0-9]{7}$", "格式示例 MSCU1234567"
                            )
                        ],
                    ),
                ),
                ("seal", models.CharField(blank=True, max_length=40)),
                ("returned", models.BooleanField(default=False)),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
                (
                    "shipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="containers",
                        to="ops.shipment",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="charge",
            name="shipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="charges",
                to="ops.shipment",
            ),
        ),
        migrations.CreateModel(
            name="Task",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("number", models.CharField(editable=False, max_length=22)),
                ("title", models.CharField(max_length=150)),
                ("notes", models.TextField(blank=True, max_length=1000)),
                ("due_on", models.DateField()),
                (
                    "priority",
                    models.CharField(
                        choices=[("high", "紧急"), ("normal", "普通")],
                        default="normal",
                        max_length=10,
                    ),
                ),
                ("completed_at", models.DateTimeField(null=True)),
                ("resolution", models.CharField(blank=True, max_length=300)),
                ("source", models.CharField(blank=True, max_length=50)),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="ops.membership",
                    ),
                ),
                (
                    "shipment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="tasks",
                        to="ops.shipment",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="ops.workspace"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.AddConstraint(
            model_name="consol",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="consol_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="consol",
            constraint=models.UniqueConstraint(
                condition=models.Q(("mbl", ""), _negated=True),
                fields=("workspace", "mbl"),
                name="mbl_per_workspace",
            ),
        ),
        migrations.AddConstraint(
            model_name="customer",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="customer_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="customer",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("name"),
                models.F("workspace"),
                name="customer_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="enquiry",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="enquiry_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="enquiry",
            constraint=models.UniqueConstraint(
                fields=("workspace", "source_hash"), name="unique_enquiry"
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                fields=("charge", "reference"), name="unique_payment_reference"
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount__gt", 0)), name="positive_payment"
            ),
        ),
        migrations.AddConstraint(
            model_name="rate",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="rate_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="quote",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="quote_number"
            ),
        ),
        migrations.AddIndex(
            model_name="shipment",
            index=models.Index(
                fields=["workspace", "stage"], name="ops_shipmen_workspa_b01586_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="shipment",
            index=models.Index(
                fields=["workspace", "-updated_at"],
                name="ops_shipmen_workspa_f84748_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="shipment",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="shipment_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="shipment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("hbl", ""), _negated=True),
                fields=("workspace", "hbl"),
                name="hbl_per_workspace",
            ),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="document_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.UniqueConstraint(
                condition=models.Q(("archived_reason", "")),
                fields=("shipment", "kind", "checksum"),
                name="active_document",
            ),
        ),
        migrations.AddConstraint(
            model_name="container",
            constraint=models.UniqueConstraint(
                condition=models.Q(("returned", False)),
                fields=("workspace", "code"),
                name="unique_assigned_box",
            ),
        ),
        migrations.AddConstraint(
            model_name="charge",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="charge_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="charge",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount__gt", 0)), name="positive_charge"
            ),
        ),
        migrations.AddConstraint(
            model_name="task",
            constraint=models.UniqueConstraint(
                fields=("workspace", "number"), name="task_number"
            ),
        ),
    ]
