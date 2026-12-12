# SPDX-FileCopyrightText: 2026 yangbobo2021
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ops", "0003_task_rules"),
    ]

    operations = [
        migrations.CreateModel(
            name="Attachment",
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
                ("filename", models.CharField(max_length=200)),
                ("mime", models.CharField(max_length=80)),
                ("data", models.BinaryField()),
                ("checksum", models.CharField(max_length=64)),
                ("text", models.TextField(blank=True)),
                ("kind", models.CharField(default="other", max_length=20)),
                (
                    "enquiry",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="attachments",
                        to="ops.enquiry",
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
    ]
