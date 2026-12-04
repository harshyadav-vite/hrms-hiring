"""The data of one printed interview sheet (plan "Viewing and printing", H15, AS-18).

The browser renders the A4 page from this JSON; the server decides what may be on it:

* contact is masked unless the viewer holds ``applications.contact.view`` **on that job**;
* compensation answers are left out unless the viewer holds ``applications.compensation.view`` on
  that job (then they are decrypted here and the unmask is logged, see ``printing.services``);
* the test score is included only for someone who holds ``assessments.view`` on the job;
* the negotiated salary and the answer key are never read here.

Answers are turned into plain display lines on the server, so no document id, option id or other
internal value reaches the page.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from apps.applications.models import Answer, Application
from apps.applications.selectors import COMPENSATION_KEY, CONTACT_KEY, Viewer
from apps.assessments import selectors as assessment_selectors
from apps.companies.selectors import logo_url
from apps.interviews.emails import round_name
from apps.interviews.models import Interview
from core.base_models import json_safe
from core.masking import mask_email, mask_phone

LINE_MAX = 2000
HIDDEN_TYPES = ("compensation",)


def _iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat().replace("+00:00", "Z") if value else None


def _clip(text: str) -> str:
    """Trim, drop control characters (keeping line breaks) and cap the length."""
    cleaned = "".join(c for c in str(text) if c in "\n\t" or c >= " " and c != "\x7f")
    return cleaned.strip()[:LINE_MAX]


def _humanise(key: str) -> str:
    out = ""
    for char in key:
        out += (" " + char.lower()) if char.isupper() else char
    return out.replace("_", " ").strip().capitalize()


def _lines(question: dict, value: Any) -> list[str]:
    """Display lines for one answer. Nothing internal (ids, upload tokens) is printed."""
    options = {o.get("id"): o.get("label", "") for o in question.get("options") or []}
    if value is None or value == "" or value == []:
        return []
    if isinstance(value, bool):
        return ["Yes" if value else "No"]
    if isinstance(value, (int, float)):
        return [str(value)]
    if isinstance(value, str):
        return [_clip(value)] if value.strip() else []
    if isinstance(value, dict):
        if "optionId" in value:
            if value["optionId"] == "other":
                return [_clip(f"Other: {value.get('other', '')}")]
            return (
                [_clip(options.get(value["optionId"], ""))] if value["optionId"] in options else []
            )
        if "filename" in value:
            return [_clip(value.get("filename", ""))]
        parts = [
            f"{_humanise(k)}: {v}"
            for k, v in value.items()
            if isinstance(v, (str, int, float)) and str(v).strip() and "id" not in k.lower()
        ]
        return [_clip(" · ".join(parts))] if parts else []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, str) and item in options:
                out.append(_clip(options[item]))
            else:
                out.extend(_lines(question, item))
        return out
    return []


def _mask_line(question: dict, line: str, *, unmasked: bool) -> str:
    if unmasked:
        return line
    system = question.get("system")
    fmt = (question.get("validation") or {}).get("format")
    if system == "phone":
        return mask_phone(line)
    if system == "email" or fmt == "email":
        return mask_email(line)
    return line


def sections_for(application: Application, viewer: Viewer) -> tuple[list[dict], bool, list[str]]:
    """``(sections, compensation_included, compensation_question_ids)``: the answered questions by
    section, contact masked and compensation left out per this viewer."""
    job = application.job_post
    schema = application.form_version.schema
    unmasked = viewer.can(job, CONTACT_KEY)
    can_comp = viewer.can(job, COMPENSATION_KEY)
    rows = {a.question_id: a for a in Answer.objects.filter(application=application)}
    sections: list[dict] = []
    compensation_ids: list[str] = []
    for section in schema.get("sections", []):
        items: list[dict] = []
        for question in section.get("items", []):
            row = rows.get(question["id"])
            if row is None:
                continue
            if row.sensitive or question.get("type") in HIDDEN_TYPES:
                if not can_comp:
                    continue
                compensation_ids.append(question["id"])
                value = row.get_value(can_view_sensitive=True)
            else:
                value = row.get_value(can_view_sensitive=False)
            lines = [
                _mask_line(question, line, unmasked=unmasked) for line in _lines(question, value)
            ]
            if lines:
                items.append(
                    {
                        "id": question["id"],
                        "label": _clip(question.get("label", "")),
                        "lines": lines,
                    }
                )
        if items:
            sections.append(
                {
                    "id": section.get("id", ""),
                    "title": _clip(section.get("title", "")),
                    "items": items,
                }
            )
    return sections, bool(compensation_ids), compensation_ids


def _interview_for(application: Application, interview: Interview | None) -> Interview | None:
    if interview is not None:
        return interview
    return (
        Interview.objects.filter(application=application)
        .exclude(state="cancelled")
        .order_by("-round_no", "-starts_at")
        .first()
    )


def _score_for(ctx, application: Application, viewer: Viewer) -> dict | None:
    job = application.job_post
    if assessment_selectors.VIEW_KEY not in viewer.keys(job):
        return None
    current = assessment_selectors.current_assessment(job)
    result = assessment_selectors.latest_result(application.pk)
    if current is None and result is None:
        return None
    return {
        "maxMarks": assessment_selectors.marks_out(current.max_marks) if current else None,
        "passMarks": assessment_selectors.marks_out(current.pass_marks) if current else None,
        "result": None
        if result is None
        else {
            "attended": result["attended"],
            "marks": result["marks"],
            "maxMarks": result["maxMarks"],
            "passMarks": result["passMarks"],
            "setLabel": result["setLabel"],
            "remark": result["remark"],
            "enteredBy": result["enteredBy"],
            "enteredAt": result["enteredAt"],
        },
    }


def sheet_payload(
    ctx,
    application: Application,
    viewer: Viewer,
    *,
    printed_at: dt.datetime,
    interview: Interview | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """``(sheet, compensation_question_ids)`` for one candidate as ``viewer`` may see them."""
    job = application.job_post
    candidate = application.candidate
    unmasked = viewer.can(job, CONTACT_KEY)
    slot = _interview_for(application, interview)
    sections, _included, compensation_ids = sections_for(application, viewer)
    sheet: dict[str, Any] = {
        "applicationId": str(application.pk),
        "number": application.number,
        "company": {"name": ctx.company.name, "logoUrl": logo_url(ctx.company)},
        "job": {"title": job.title, "department": job.department.name},
        "round": None
        if slot is None
        else {"no": slot.round_no, "name": round_name(job, slot.round_no)},
        "slot": None
        if slot is None
        else {
            "startsAt": _iso(slot.starts_at),
            "durationMinutes": slot.duration_minutes,
            "mode": slot.mode,
            "venue": slot.venue if slot.mode == "in_person" else "",
        },
        "summary": {
            "candidateName": candidate.full_name,
            "email": candidate.email if unmasked else mask_email(candidate.email),
            "phone": (candidate.phone if unmasked else mask_phone(candidate.phone))
            if candidate.phone
            else "",
            "contactMasked": not unmasked,
            "appliedAt": _iso(application.submitted_at),
        },
        "testScore": _score_for(ctx, application, viewer),
        "sections": sections,
        "printedBy": ctx.user.full_name if ctx.user else "",
        "printedAt": json_safe(printed_at),
    }
    return sheet, compensation_ids
