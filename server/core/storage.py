"""Files in PostgreSQL (CONTRACTS section 4.12, L01, ADR-U01-01).

Bytes live in ``DocumentBlob`` keyed by SHA-256 (identical files are stored once); each upload is
a ``Document`` row. Content is sniffed from magic numbers: the extension must agree with it.
Who may see a document is decided by the owning app through ``core.registries.document_access``.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import socket
import struct
import zipfile
from typing import Literal
from urllib.parse import quote

import structlog
from django.conf import settings
from django.db import transaction
from django.http import HttpResponse

from core import registries
from core.errors import DomainError, NotFound, ValidationFailed
from core.events import record_event
from core.models import Document, DocumentBlob

log = structlog.get_logger("hrms.storage")

FileKind = Literal["pdf", "jpg", "png", "docx", "xlsx"]

CONTENT_TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "png": "image/png",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
EXTENSIONS = {
    ".pdf": "pdf",
    ".jpg": "jpg",
    ".jpeg": "jpg",
    ".png": "png",
    ".docx": "docx",
    ".xlsx": "xlsx",
}
ZIP_MAX_UNCOMPRESSED = 50 * 1024 * 1024
ZIP_MAX_ENTRIES = 2000


class FileError(DomainError):
    http_status = 400
    title = "That file cannot be accepted"


def _refuse(code: str, detail: str) -> FileError:
    error = FileError(detail, code=code)
    error.http_status = 413 if code == "FILE_TOO_LARGE" else 400
    return error


def _sniff_zip(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if (
                len(infos) > ZIP_MAX_ENTRIES
                or sum(i.file_size for i in infos) > ZIP_MAX_UNCOMPRESSED
            ):
                raise _refuse(
                    "FILE_CONTENT_MISMATCH", "That file is too complex to be a normal document."
                )
            names = {i.filename for i in infos}
    except zipfile.BadZipFile:
        return None
    if "[Content_Types].xml" not in names:
        return None
    if any(n.startswith("word/") for n in names):
        return "docx"
    if any(n.startswith("xl/") for n in names):
        return "xlsx"
    return None


def sniff(data: bytes) -> str | None:
    """The real type from magic numbers, or None if it is none of the five we accept."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"PK\x03\x04"):
        return _sniff_zip(data)
    return None


def clean_filename(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "", base).strip(" .")
    return (base or "file")[:255]


def scan(data: bytes) -> str:
    """ClamAV hook (B06): off by default. Returns skipped | clean | infected."""
    if not settings.CLAMAV_ENABLED:
        return Document.SCAN_SKIPPED
    host, _, port = (settings.CLAMAV_HOST or "127.0.0.1:3310").partition(":")
    try:
        with socket.create_connection((host, int(port or 3310)), timeout=10) as sock:
            sock.sendall(b"zINSTREAM\0")
            for start in range(0, len(data), 8192):
                chunk = data[start : start + 8192]
                sock.sendall(struct.pack("!I", len(chunk)) + chunk)
            sock.sendall(struct.pack("!I", 0))
            reply = sock.recv(4096).decode(errors="replace")
    except OSError:
        log.error("storage.scan_unavailable")
        raise _refuse(
            "FILE_INFECTED", "The file could not be scanned. Please try again later."
        ) from None
    if "FOUND" in reply:
        raise _refuse("FILE_INFECTED", "That file was blocked because it may contain a virus.")
    return Document.SCAN_CLEAN


def put_file(
    *,
    data: bytes,
    filename: str,
    allowed: set[FileKind],
    max_bytes: int,
    owner_type: str,
    owner_id=None,
    company=None,
    kind: str = "",
    actor=None,
    request=None,
) -> Document:
    if not data:
        raise _refuse("FILE_EMPTY", "That file is empty.")
    if len(data) > max_bytes:
        raise _refuse(
            "FILE_TOO_LARGE", f"That file is larger than the {max_bytes // (1024 * 1024)} MB limit."
        )
    name = clean_filename(filename)
    ext_kind = EXTENSIONS.get(os.path.splitext(name)[1].lower())
    if ext_kind is None or ext_kind not in allowed:
        wanted = ", ".join(sorted(allowed))
        raise _refuse("FILE_TYPE_NOT_ALLOWED", f"This file type is not allowed. Upload: {wanted}.")
    actual = sniff(data)
    if actual != ext_kind:
        raise _refuse(
            "FILE_CONTENT_MISMATCH",
            "The file content does not match its type. Save it again in the right format.",
        )
    scan_status = scan(data)

    digest = hashlib.sha256(data).hexdigest()
    DocumentBlob.objects.bulk_create(
        [DocumentBlob(sha256=digest, data=data, size_bytes=len(data))], ignore_conflicts=True
    )
    ip = None
    if request is not None:
        from core.clientip import client_ip

        ip = client_ip(getattr(request, "_request", request))
    document = Document.objects.create(
        company=company,
        owner_type=owner_type,
        owner_id=owner_id,
        kind=kind,
        original_filename=name,
        content_type=CONTENT_TYPES[actual],
        size_bytes=len(data),
        sha256_id=digest,
        uploaded_by=actor if getattr(actor, "pk", None) else None,
        uploaded_ip=ip,
        scan_status=scan_status,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    record_event(
        event_type="document.uploaded",
        actor=actor,
        company=company,
        subject=document,
        request=request,
        payload={"filename": name, "size": len(data), "owner_type": owner_type, "kind": kind},
    )
    return document


def _kind_of(document: Document) -> str | None:
    return next(
        (kind for kind, ctype in CONTENT_TYPES.items() if ctype == document.content_type), None
    )


def attach(
    document_ids: list,
    *,
    owner_type: str,
    owner_id,
    company,
    allowed: set[str] | None = None,
    max_bytes: int | None = None,
) -> None:
    """Link pending uploads to their owner, inside the caller's transaction.

    Each document is locked (``select_for_update``). A pending upload (``owner_id`` NULL) may be
    attached once; one that is already attached must match **both** ``owner_type`` and ``owner_id``
    (so a retry is a no-op) or it is ``FILE_IN_USE``. It must belong to ``company`` or to no
    company yet (a candidate's upload takes the company now); a missing or other-company file is
    ``FILE_NOT_FOUND`` and never revealed as someone else's.

    The target owner type's rules are applied now, not only at upload: ``allowed`` / ``max_bytes``
    if given, else what ``core.registries.file_rules`` has for ``owner_type``. So an upload
    accepted under a looser owner type cannot be attached to a stricter one
    (``FILE_TYPE_NOT_ALLOWED``, ``FILE_TOO_LARGE``). Nothing changes unless every file passes.
    """
    company_id = getattr(company, "pk", company)
    if company_id is None:
        raise ValueError("attach() needs the owning company")
    if allowed is None and max_bytes is None:
        rules = registries.file_rules.rules_for(owner_type)
        if rules is not None:
            allowed, max_bytes = set(rules.allowed), rules.max_bytes
    ids = list(dict.fromkeys(document_ids))
    with transaction.atomic():
        docs = list(Document.objects.select_for_update().filter(pk__in=ids))
        if len(docs) != len(ids) or any(d.company_id not in (None, company_id) for d in docs):
            raise NotFound(
                "One of the uploaded files could not be found. Upload it again.",
                code="FILE_NOT_FOUND",
            )
        if any(
            d.owner_id is not None and (d.owner_id, d.owner_type) != (owner_id, owner_type)
            for d in docs
        ):
            raise ValidationFailed(
                "One of the files is already used elsewhere. Upload it again.", code="FILE_IN_USE"
            )
        for doc in docs:
            if allowed is not None and _kind_of(doc) not in allowed:
                raise _refuse(
                    "FILE_TYPE_NOT_ALLOWED",
                    f"{doc.original_filename} is not an allowed type here. Upload: "
                    f"{', '.join(sorted(allowed))}.",
                )
            if max_bytes is not None and doc.size_bytes > max_bytes:
                raise _refuse(
                    "FILE_TOO_LARGE",
                    f"{doc.original_filename} is larger than the "
                    f"{max_bytes // (1024 * 1024)} MB limit here.",
                )
        Document.objects.filter(pk__in=[d.pk for d in docs]).update(
            owner_type=owner_type, owner_id=owner_id, company_id=company_id
        )


def read_bytes(document: Document) -> bytes:
    blob = DocumentBlob.objects.only("data").get(pk=document.sha256_id)
    return bytes(blob.data)


def _disposition(kind: str, filename: str) -> str:
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


def file_response(
    document: Document,
    *,
    disposition: Literal["inline", "attachment"],
    request,
    ctx=None,
    event_type: str = "document.viewed",
) -> HttpResponse:
    data = read_bytes(document)
    record_event(
        event_type=event_type,
        company=document.company,
        subject=document,
        request=request,
        payload={"filename": document.original_filename, "size": document.size_bytes},
    )
    response = HttpResponse(data, content_type=document.content_type)
    response["Content-Disposition"] = _disposition(disposition, document.original_filename)
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = "private, no-store"
    response["Content-Length"] = str(len(data))
    return response


def pdf_page_count(data: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(data)).pages)


def is_valid_pdf(data: bytes) -> bool:
    try:
        return pdf_page_count(data) > 0 and data.startswith(b"%PDF-")
    except Exception:  # noqa: BLE001
        return False
