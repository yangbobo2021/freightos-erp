# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only the documents actually included in a reviewed electronic pack can leave it."""

from email.message import EmailMessage
from email.policy import SMTP
from hashlib import sha256

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models.functions import Length
from django.utils import timezone

from ..access import Conflict
from ..boards.freight import ensure
from ..dossiers import service as papers
from ..files import TYPES
from ..models import Document

EXTENSIONS = {mime: suffix for suffix, mime in TYPES.items()}
LIMIT = 16 * 1024 * 1024


def checked_address(mail):
    try:
        validate_email(mail)
    except ValidationError:
        return False
    return mail.isascii() and "\n" not in mail and "\r" not in mail


def recipient(j, org, role, site):
    ensure(org.workspace_id == j.workspace_id and org.active, "请选择本公司的在用往来单位。")
    if role == "agent":
        ensure("agent" in org.relations and org.pk != j.customer_id, "请核对独立代理及其在用身份。")
    else:
        ensure(role == "customer" and org.pk == j.customer_id, "本通知只可发给本票委托客户。")
    if site:
        ensure(
            site.active and site.party_id == org.pk and site.workspace_id == j.workspace_id,
            "网点不属于指定收件方或已停用。",
        )
    channel = site or org
    return dict(
        id=org.pk,
        number=org.number,
        name=org.name,
        locale=org.locale,
        country=org.country,
        audience=role,
        site=site.pk if site else None,
        location=site.label if site else "",
        contact=channel.contact,
        email=channel.email,
    )


def batch(p, j, party, when=None):
    if not p:
        return None
    ensure(
        p.workspace_id == j.workspace_id
        and p.shipment_id == j.pk
        and p.recipient == party["name"]
        and p.direction == "out"
        and p.medium == "electronic"
        and p.purpose in ("trade", "delivery", "custom")
        and p.state == "ready",
        "只能关联本票向同一接收方交出的已复核电子清单。",
    )
    h = papers.check(p, when or timezone.localdate())
    ensure(
        h.state == "ready" and h.reviewer_id and h.reviewer_id != h.author_id, "交单尚未独立复核。"
    )
    included = set(h.snapshot["included"])
    records = [x for x in h.snapshot["contents"]["items"] if x["item"] in included]
    ensure(records and len(records) == len(included), "请核对实际交付范围。")
    ids = [x["document"] for x in records]
    metadata = {
        d: (size, mime)
        for d, size, mime in Document.objects.filter(
            shipment=j, workspace_id=j.workspace_id, pk__in=ids
        )
        .annotate(size=Length("data"))
        .values_list("pk", "size", "mime")
    }
    sizes = {d: size for d, (size, mime) in metadata.items()}
    ensure(
        len(sizes) == len(ids) and all(sizes.values()) and sum(sizes.values()) <= LIMIT,
        "同一附件不得重复。请核实文件，单次附件上限 16 MB。",
    )
    files = []
    for idx, row in enumerate(records, 1):
        ensure(
            row["kind"] != "mbl" or j.direct or party["audience"] == "agent",
            "客户仅可接收本票分单或直运单。请核对交单范围。",
        )
        mime = metadata[row["document"]][1]
        ensure(mime in EXTENSIONS, "请检查文件格式。")
        files.append(
            dict(
                document=row["document"],
                number=row["number"],
                version=row["version"],
                kind=row["kind"],
                checksum=row["checksum"],
                mime=mime,
                size=sizes[row["document"]],
                name=f"{row['kind']}-{idx:02d}{EXTENSIONS[mime]}",
            )
        )
    return dict(id=p.pk, number=p.number, revision=p.revision, issue=h.pk, files=files)


def read_file(j, meta):
    d = Document.objects.filter(
        shipment=j,
        workspace_id=j.workspace_id,
        pk=meta["document"],
        version=meta["version"],
        reviewed_by__isnull=False,
        archived_reason="",
        checksum=meta["checksum"],
        mime=meta["mime"],
    ).first()
    if (
        not d
        or len(d.data) != meta["size"]
        or sha256(bytes(d.data)).hexdigest() != meta["checksum"]
    ):
        raise Conflict("附件原件或校验值已变化，请重整交单。")
    return bytes(d.data)


def message(j, v):
    party = v.basis["recipient"]
    ensure(checked_address(party["email"]), "请在往来单位或指定网点登记一个有效的邮件地址。")
    m = EmailMessage(policy=SMTP)
    m["To"] = party["email"]
    m["Subject"] = v.subject
    m["X-Unsent"] = "1"
    m.set_content(v.text, charset="utf-8")
    for f in (v.basis["pack"] or {}).get("files", []):
        typ, sub = f["mime"].split("/", 1)
        m.add_attachment(read_file(j, f), maintype=typ, subtype=sub, filename=f["name"])
    return m.as_bytes(), "message/rfc822"
