"""Flow helpers for the v1.6 integration tests (U58).

Job and requisition steps come from the W2 helpers, candidate steps from the W3 helpers. The v1.6
steps (rehire requisition, rehire defaults, rich text bodies, masters) are defined here.
"""

from __future__ import annotations

from tests.integration.w2.helpers import (  # noqa: F401  (re-exported for the test modules)
    FUTURE,
    approve_requisition,
    assign_offer_template,
    base,
    check_offer_template,
    checklist_schema,
    create_job,
    form_question,
    job_action,
    job_url,
    patch_job,
    publish_form,
    publish_ready_job,
    raise_requisition,
    requisition_body,
    set_checklist,
    set_panel,
    set_test_set,
    submit_requisition,
    upload_offer_template,
)
from tests.integration.w3.helpers import (  # noqa: F401
    answers,
    form_token_aged,
    public_base_job,
    sign_in_candidate,
    status_token_from,
    status_url,
    submit,
    upload_resume,
)


def ok(resp, status: int = 200):
    assert resp.status_code == status, f"{resp.status_code}: {resp.content[:400]!r}"
    return resp.json()


def rehire_body(department, **over) -> dict:
    body = requisition_body(
        department,
        reason="rehire",
        justification="Returning employee",
        formerEmployeeName="Asha Rao",
        formerEmployeeId="E0042",
    )
    body.update(over)
    return body


def raise_rehire(api, hm, company, department, **over) -> str:
    resp = api(hm).post(
        f"{base(company)}/requisitions", rehire_body(department, **over), format="json"
    )
    return str(ok(resp, 201)["id"])


def rehire_defaults_url(company) -> str:
    return f"{base(company)}/settings/rehire-defaults"


def job_detail(api, user, company, job_id) -> dict:
    return ok(api(user).get(job_url(company, job_id)))


def public_job(anon, job) -> dict:
    return ok(anon.get(public_base_job(job)))
