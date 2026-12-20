"""Form answer lists on the server (U55): ``optionSource`` and ``degreeSuggestions``.

The options are copied into the schema by the builder, so the server only checks the shape, that
the named list belongs to the company, and that visitors never see the bookmark.
"""

import copy

import pytest

from apps.forms.engine import validate_schema
from apps.forms.factories import application_schema, ensure_form_version
from apps.forms.models import Form, FormTemplate, FormVersion
from apps.forms.option_sources import QUALIFICATIONS_SOURCE_ID, public_schema
from apps.forms.selectors import published_version
from apps.forms.tests.test_form_api import BASE, open_draft, publish, save, url, with_extra
from apps.jobs.factories import JobPostFactory
from apps.masters.models import AnswerList, AnswerListItem
from core.testing.asserts import assert_problem

pytestmark = pytest.mark.django_db


def detail_url(company, slug):
    return f"/api/v1/public/companies/{company.slug}/jobs/{slug}"


@pytest.fixture
def job(company, department):
    return JobPostFactory(company=company, requisition__department=department, state="draft")


@pytest.fixture
def notice_list(company):
    lst = AnswerList.objects.create(company=company, name="Notice period")
    for i, label in enumerate(["Immediate", "15 days", "30 days"]):
        AnswerListItem.objects.create(company=company, answer_list=lst, label=label, position=i)
    return lst


def list_question(source=None, qid="qnotice01", **extra):
    q = {
        "id": qid,
        "type": "dropdown",
        "label": "Notice period",
        "required": False,
        "pii": "none",
        "options": [
            {"id": "o0123456789ab", "label": "Immediate"},
            {"id": "o0123456789cd", "label": "15 days"},
        ],
    }
    if source is not None:
        q["optionSource"] = source
    q.update(extra)
    return q


def answer_list_source(lst):
    return {"type": "answerList", "id": str(lst.pk), "name": lst.name}


def saved_question(client, job, question):
    draft = open_draft(client, job)
    resp = save(client, job, with_extra(draft["schema"], question))
    return resp


# --- save ---------------------------------------------------------------------------------------


def test_a_list_of_the_company_is_kept_on_the_draft(api, hr_admin, job, notice_list):
    client = api(hr_admin)
    resp = saved_question(client, job, list_question(answer_list_source(notice_list)))
    assert resp.status_code == 200, resp.content
    stored = Form.objects.get(job_post=job).draft_schema["sections"][1]["items"][0]
    assert stored["optionSource"] == answer_list_source(notice_list)
    assert open_draft(client, job)["schema"]["sections"][1]["items"][0]["optionSource"][
        "id"
    ] == str(notice_list.pk)


def test_the_qualifications_list_uses_the_fixed_source_id(api, hr_admin, job):
    source = {
        "type": "qualifications",
        "id": str(QUALIFICATIONS_SOURCE_ID),
        "name": "Qualifications",
    }
    assert saved_question(api(hr_admin), job, list_question(source)).status_code == 200


def test_a_list_of_another_company_is_refused(api, hr_admin, job, other_company):
    foreign = AnswerList.objects.create(company=other_company, name="Theirs")
    resp = saved_question(api(hr_admin), job, list_question(answer_list_source(foreign)))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "sections[1].items[0].optionSource" in body["fieldErrors"]


@pytest.mark.parametrize("which", ["other", "own"])
def test_qualifications_with_any_company_id_are_refused(
    api, hr_admin, job, company, other_company, which
):
    row_id = other_company.pk if which == "other" else company.pk
    source = {"type": "qualifications", "id": str(row_id), "name": "Qualifications"}
    resp = saved_question(api(hr_admin), job, list_question(source))
    body = assert_problem(resp, 400, "VALIDATION_ERROR")
    assert "sections[1].items[0].optionSource" in body["fieldErrors"]


def test_an_unknown_list_id_is_refused(api, hr_admin, job):
    source = {"type": "answerList", "id": "0193a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b", "name": "Ghost"}
    assert_problem(
        saved_question(api(hr_admin), job, list_question(source)), 400, "VALIDATION_ERROR"
    )


def test_a_refused_save_changes_nothing(api, hr_admin, job, other_company):
    client = api(hr_admin)
    before = open_draft(client, job)
    foreign = AnswerList.objects.create(company=other_company, name="Theirs")
    save(client, job, with_extra(before["schema"], list_question(answer_list_source(foreign))))
    assert open_draft(client, job)["schema"] == before["schema"]


def test_a_list_switched_off_later_does_not_block_saving_the_draft(api, hr_admin, job, notice_list):
    client = api(hr_admin)
    question = list_question(answer_list_source(notice_list))
    assert saved_question(client, job, question).status_code == 200
    AnswerList.objects.filter(pk=notice_list.pk).update(status="inactive")
    draft = open_draft(client, job)
    assert save(client, job, draft["schema"]).status_code == 200


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: {**s, "extra": "x"},
        lambda s: {**s, "type": "skills"},
        lambda s: {k: v for k, v in s.items() if k != "name"},
        lambda s: {**s, "id": "not-a-uuid"},
        lambda s: {**s, "name": "n" * 121},
        lambda s: "answerList",
    ],
    ids=["unknown-key", "bad-type", "no-name", "bad-id", "long-name", "not-an-object"],
)
def test_a_malformed_option_source_is_refused(api, hr_admin, job, notice_list, mutate):
    source = mutate(answer_list_source(notice_list))
    body = assert_problem(
        saved_question(api(hr_admin), job, list_question(source)), 400, "VALIDATION_ERROR"
    )
    assert any("optionSource" in path for path in body["fieldErrors"])


def test_an_option_source_on_a_text_question_is_refused(api, hr_admin, job, notice_list):
    question = list_question(answer_list_source(notice_list), type="short_text")
    del question["options"]
    assert_problem(saved_question(api(hr_admin), job, question), 400, "VALIDATION_ERROR")


# --- degree suggestions ---------------------------------------------------------------------------


def education(**extra):
    q = {
        "id": "qedu00001",
        "type": "education",
        "label": "Education",
        "required": False,
        "pii": "none",
    }
    q.update(extra)
    return q


def test_degree_suggestions_are_stored(api, hr_admin, job):
    resp = saved_question(
        api(hr_admin), job, education(degreeSuggestions=["B.Com", "M.Com", "MBA"])
    )
    assert resp.status_code == 200, resp.content
    stored = Form.objects.get(job_post=job).draft_schema["sections"][1]["items"][0]
    assert stored["degreeSuggestions"] == ["B.Com", "M.Com", "MBA"]


@pytest.mark.parametrize(
    "value",
    [["x"] * 101, ["d" * 501], ["B.Com", 3], "B.Com", ["B.Com", " "]],
    ids=["too-many", "too-long", "not-text", "not-a-list", "blank"],
)
def test_bad_degree_suggestions_are_refused(api, hr_admin, job, value):
    resp = saved_question(api(hr_admin), job, education(degreeSuggestions=value))
    assert_problem(resp, 400, "VALIDATION_ERROR")


def test_degree_suggestions_on_another_type_are_refused(api, hr_admin, job):
    q = list_question(degreeSuggestions=["B.Com"])
    assert_problem(saved_question(api(hr_admin), job, q), 400, "VALIDATION_ERROR")


# --- templates --------------------------------------------------------------------------------------


def test_a_template_cannot_carry_a_list_of_another_company(api, hr_admin, job, other_company):
    foreign = AnswerList.objects.create(company=other_company, name="Theirs")
    schema = with_extra(
        open_draft(api(hr_admin), job)["schema"], list_question(answer_list_source(foreign))
    )
    resp = api(hr_admin).post(
        f"{BASE}/form-templates", {"name": "T", "schema": schema}, format="json"
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")
    assert FormTemplate.objects.count() == 0


def test_starting_from_a_template_with_a_foreign_list_is_refused(
    api, hr_admin, job, company, other_company
):
    foreign = AnswerList.objects.create(company=other_company, name="Theirs")
    schema = with_extra(
        open_draft(api(hr_admin), job)["schema"],
        list_question(answer_list_source(foreign)),
    )
    template = FormTemplate.objects.create(
        company=company, name="Planted", kind="application", schema=schema
    )
    resp = api(hr_admin).post(
        url(job, "form/draft/from-template"), {"templateId": str(template.pk)}, format="json"
    )
    assert_problem(resp, 400, "VALIDATION_ERROR")


# --- public payload -----------------------------------------------------------------------------------


def test_public_form_payload_has_no_option_source_but_keeps_options(anon_api, company, notice_list):
    job = JobPostFactory(company=company, state="published")
    schema = application_schema(
        [
            list_question(answer_list_source(notice_list)),
            education(degreeSuggestions=["B.Com", "MBA"]),
        ]
    )
    ensure_form_version(job, schema=schema)
    body = anon_api.get(detail_url(company, job.slug)).json()
    items = body["formSchema"]["sections"][1]["items"]
    assert "optionSource" not in items[0]
    assert [o["label"] for o in items[0]["options"]] == ["Immediate", "15 days"]
    assert items[1]["degreeSuggestions"] == ["B.Com", "MBA"]
    assert str(notice_list.pk) not in str(body)


def test_public_schema_does_not_touch_the_stored_schema():
    schema = application_schema([list_question({"type": "answerList", "id": "x", "name": "n"})])
    before = copy.deepcopy(schema)
    out = public_schema(schema)
    assert schema == before
    assert "optionSource" not in out["sections"][1]["items"][0]
    assert public_schema(None) is None


# --- snapshots ------------------------------------------------------------------------------------------


def test_master_edits_change_neither_the_draft_nor_a_published_version(
    api, hr_admin, job, notice_list
):
    client = api(hr_admin)
    assert (
        saved_question(client, job, list_question(answer_list_source(notice_list))).status_code
        == 200
    )
    assert publish(client, job).status_code == 201
    draft_before = copy.deepcopy(Form.objects.get(job_post=job).draft_schema)
    version_before = copy.deepcopy(published_version(job).schema)

    items = [{"label": "Right away"}, {"label": "45 days"}]
    resp = client.put(
        f"{BASE}/masters/answer-lists/{notice_list.pk}/items", {"items": items}, format="json"
    )
    assert resp.status_code == 200, resp.content
    again = client.put(
        f"{BASE}/masters/answer-lists/{notice_list.pk}/items", {"items": items}, format="json"
    )
    assert again.status_code == 200  # runs twice: same result
    client.patch(
        f"{BASE}/masters/answer-lists/{notice_list.pk}",
        {
            "name": "Renamed",
            "expectedUpdatedAt": AnswerList.objects.get(pk=notice_list.pk).updated_at.isoformat(),
        },
        format="json",
    )

    assert Form.objects.get(job_post=job).draft_schema == draft_before
    assert FormVersion.objects.get(form__job_post=job, version_no=1).schema == version_before
    assert validate_schema(version_before, kind="application") == []
