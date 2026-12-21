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


# --- offers (W4 world) -----------------------------------------------------------------------------


def offer_ready(api, w) -> None:
    """The W4 chain up to the verified documents: attendance, one score, the panel decision, the
    salary forward, the document request, the candidate's uploads, verification. Afterwards the
    application can get an offer preview and a released letter."""
    from tests.integration.w4.helpers import (
        candidate_browser,
        candidate_fills_documents,
        candidate_token,
        decide,
        enter_scores,
        forward_salary,
        mark_attendance,
        request_documents,
        score_row,
        verify_all,
    )

    ok(mark_attendance(api, w, w.iv_a, "present"))
    ok(mark_attendance(api, w, w.iv_b, "absent"))
    ok(enter_scores(api, w, [score_row(w.a)]))
    ok(decide(api, w, w.iv_a, w.panel_a), 201)
    ok(forward_salary(api, w, w.iv_a), 201)
    ok(request_documents(api, w), 201)
    token = candidate_token(w.a)
    browser = candidate_browser(w.a, token)
    candidate_fills_documents(browser, token)
    for response in verify_all(api, w):
        ok(response)
