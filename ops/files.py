# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
import io
import re
import zipfile
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser
from pathlib import Path

from rest_framework.exceptions import ValidationError

MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 60000
TYPES = {
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def limited(upload):
    if not upload.size or upload.size > MAX_BYTES:
        raise ValidationError("文件须为非空且不超过 8 MB。")
    return upload.read()


def open_sheet(data, *, data_only=True):
    from openpyxl import load_workbook

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if (
            len(archive.infolist()) > 1000
            or sum(i.file_size for i in archive.infolist()) > 30 * 1024 * 1024
        ):
            raise ValidationError("表格展开后过大。")
    return load_workbook(io.BytesIO(data), read_only=True, data_only=data_only, keep_links=False)


def spreadsheet(data):
    book = open_sheet(data)
    results = []
    total = 0
    try:
        for sheet in book.worksheets[:6]:
            for row in sheet.iter_rows(max_row=700, max_col=40, values_only=True):
                line = "  ".join(str(v) for v in row if v is not None)
                if line:
                    total += len(line) + 1
                    results.append(line)
                if total > MAX_TEXT:
                    return "\n".join(results)[:MAX_TEXT]
    finally:
        book.close()
    return "\n".join(results)


def pdf(data):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValidationError("请上传未加密的 PDF。")
    pages = []
    for page in reader.pages[:30]:
        pages.append(page.extract_text()[:MAX_TEXT])
        if sum(map(len, pages)) >= MAX_TEXT:
            break
    return "\n".join(pages)[:MAX_TEXT]


def read_file(filename, data, *, declaration=False):
    extension = Path(filename).suffix.lower()
    mime = "application/ld+json" if declaration and extension == ".jsonld" else TYPES.get(extension)
    if not mime:
        raise ValidationError("支持 PDF、XLSX、CSV、TXT、PNG 与 JPEG 文件。")
    try:
        if extension == ".pdf":
            if not data.startswith(b"%PDF"):
                raise ValueError()
            text = pdf(data)
        elif extension == ".xlsx":
            text = spreadsheet(data)
        elif extension in (".jpg", ".jpeg", ".png"):
            marker = b"\x89PNG\r\n\x1a\n" if extension == ".png" else b"\xff\xd8\xff"
            if not data.startswith(marker):
                raise ValueError()
            text = ""
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("gb18030")
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("无法解析文件，请检查文件格式或改用文本。") from error
    return dict(
        filename=re.sub(r"[\x00-\x1f]", "", Path(filename).name)[:200],
        data=data,
        mime=mime,
        checksum=hashlib.sha256(data).hexdigest(),
        text=text.replace("\0", "").strip()[:MAX_TEXT],
    )


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def parse_email(data, *, subject_fallback=True):
    try:
        mail = BytesParser(policy=policy.default).parsebytes(data)
        part = mail.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part else ""
        if part and part.get_content_type() == "text/html":
            parser = PlainText()
            parser.feed(text)
            text = "\n".join(parser.parts)
        sender = parseaddr(str(mail["from"] or ""))[1]
        subject = str(mail["subject"] or "Imported mail")[:250]
        attachments = []
        for section in mail.iter_attachments():
            if section.get_content_disposition() == "inline":
                continue
            filename = section.get_filename()
            if not filename or len(attachments) >= 10:
                raise ValidationError("附件须具名，最多十个。")
            file = read_file(filename, section.get_payload(decode=True))
            if "packing" in filename.lower() or "装箱" in filename:
                file["kind"] = "packing"
            if "invoice" in filename.lower() or "发票" in filename:
                file["kind"] = "invoice"
            attachments.append(file)
        if len(text) > MAX_TEXT:
            raise ValidationError("邮件正文超过 6 万字。")
        body = text.strip() or (subject if subject_fallback else "")
        return {"sender": sender, "subject": subject, "body": body}, attachments
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("请上传可读的 EML 邮件。") from error
