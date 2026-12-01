"""QR code of a job post's public link (F14): PNG and SVG. The A4 poster is a client print route
that places this image with the logo, title and URL."""

from __future__ import annotations

import io
from typing import Literal

import segno

from apps.jobs.models import JobPost
from apps.jobs.selectors import public_url

QUIET_ZONE = 4  # modules, the QR standard's minimum
DEFAULT_SCALE = 10
MAX_SCALE = 40


def make_qr(job: JobPost) -> segno.QRCode:
    """Error correction M: survives a smudge on a printed poster without a dense code."""
    return segno.make(public_url(job), error="m", micro=False)


def render_qr(job: JobPost, fmt: Literal["png", "svg"], *, scale: int = DEFAULT_SCALE) -> bytes:
    scale = max(1, min(int(scale), MAX_SCALE))
    out = io.BytesIO()
    qr = make_qr(job)
    if fmt == "svg":
        qr.save(out, kind="svg", scale=scale, border=QUIET_ZONE, xmldecl=False, nl=False)
    else:
        qr.save(out, kind="png", scale=scale, border=QUIET_ZONE)
    return out.getvalue()
