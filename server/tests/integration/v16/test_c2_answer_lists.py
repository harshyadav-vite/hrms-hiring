"""Answer lists against a published form version (U58, v1.6 item 9a; SEC-V16-02/04).

A published version never changes, even when the master list is edited; the draft keeps the
options it was saved with until someone refreshes it. Another company's list id is refused, and
the public form payload never carries ``optionSource``.
"""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.forms.models import FormVersion
from apps.jobs.models import JobPost
from tests.integration.v16.helpers import base, create_job, ok, publish_form
from tests.integration.w2.helpers import (
    add_form_question,
    approve_requisition,
    raise_requisition,
    submit_requisition,
)
from tests.integration.w3.helpers import public_base_job

pytestmark = pytest.mark.django_db


def _option(label: str) -> dict:
    return {"id": "o" + uuid.uuid4().hex[:12], "label": label}


def _list(api, user, company, name: str, labels: list[str]) -> str:
    lst = ok(
        api(user).post(f"{base(company)}/masters/answer-lists", {"name": name}, format="json"),
        201,
    )
    list_id = str(lst["id"])
    resp = api(user).put(
        f"{base(company)}/masters/answer-lists/{list_id}/items",
        {"items": [{"label": label} for label in labels]},
        format="json",
    )
    ok(resp)
    return list_id


def _question(options: list[dict], source: dict | None) -> dict:
    question = {
        "id": "qnotice1",
        "type": "dropdown",
        "label": "Notice period",
        "required": False,
        "pii": "none",
        "validation": {},
        "options": options,
    }
    if source is not None:
        question["optionSource"] = source
    return question


def _job(api, hiring_manager, hr_admin, recruiter, company, department):
    req = raise_requisition(api, hiring_manager, company, department)
    ok(submit_requisition(api, hiring_manager, company, req))
    ok(approve_requisition(api, hr_admin, company, req))
    return str(ok(create_job(api, recruiter, company, req), 201)["id"])


def _labels(options) -> list[str]:
    return [o["label"] for o in options]


def test_published_version_never_changes_when_the_master_list_is_edited(
    company, department, hiring_manager, hr_admin, recruiter, api
):
    list_id = _list(api, hr_admin, company, "Notice period", ["Immediate", "30 days"])
    job_id = _job(api, hiring_manager, hr_admin, recruiter, company, department)
    options = [_option("Immediate"), _option("30 days")]
    source = {"type": "answerList", "id": list_id, "name": "Notice period"}
    ok(add_form_question(api, recruiter, company, job_id, _question(options, source)))
    ok(publish_form(api, recruiter, company, job_id), 201)

    ok(
        api(hr_admin).put(
            f"{base(company)}/masters/answer-lists/{list_id}/items",
            {"items": [{"label": "Immediate"}, {"label": "15 days"}]},
            format="json",
        )
    )
    version = FormVersion.objects.filter(form__job_post_id=job_id).order_by("version_no").first()
    question = next(
        q for sec in version.schema["sections"] for q in sec["items"] if q["id"] == "qnotice1"
    )
    assert _labels(question["options"]) == ["Immediate", "30 days"]
    assert [o["id"] for o in question["options"]] == [o["id"] for o in options]


def test_another_companys_list_id_is_refused_in_the_draft(
    company, other_company, department, hiring_manager, hr_admin, recruiter, outsider, api
):
    foreign = _list(api, outsider, other_company, "Foreign list", ["Immediate"])
    job_id = _job(api, hiring_manager, hr_admin, recruiter, company, department)
    options = [_option("Immediate")]
    source = {"type": "answerList", "id": foreign, "name": "Foreign list"}
    resp = add_form_question(api, recruiter, company, job_id, _question(options, source))
    assert resp.status_code == 400, resp.content[:300]


def test_option_source_keys_are_strict(
    company, department, hiring_manager, hr_admin, recruiter, api
):
    list_id = _list(api, hr_admin, company, "Strict list", ["Immediate"])
    job_id = _job(api, hiring_manager, hr_admin, recruiter, company, department)
    source = {"type": "answerList", "id": list_id, "name": "Strict list", "extra": "x"}
    resp = add_form_question(
        api, recruiter, company, job_id, _question([_option("Immediate")], source)
    )
    assert resp.status_code == 400, resp.content[:300]


def test_the_public_form_payload_never_carries_option_source(
    company, department, hiring_manager, hr_admin, recruiter, api, anon_api
):
    list_id = _list(api, hr_admin, company, "Public list", ["Immediate", "30 days"])
    job_id = _job(api, hiring_manager, hr_admin, recruiter, company, department)
    source = {"type": "answerList", "id": list_id, "name": "Public list"}
    ok(
        add_form_question(
            api,
            recruiter,
            company,
            job_id,
            _question([_option("Immediate"), _option("30 days")], source),
        )
    )
    ok(publish_form(api, recruiter, company, job_id), 201)
    JobPost.objects.filter(pk=job_id).update(
        state="published", visibility="public", published_at=timezone.now()
    )
    job = JobPost.objects.get(pk=job_id)
    text = repr(ok(anon_api.get(public_base_job(job))))
    assert "optionSource" not in text
    assert list_id not in text
