import pytest

from core.testing.asserts import assert_event

pytestmark = pytest.mark.django_db
URL = "/api/v1/c/vdtc/masters/departments"


def test_create_list_and_event(api, hr_admin, company):
    resp = api(hr_admin).post(URL, {"name": "Audit", "code": "aud"}, format="json")
    assert resp.status_code == 201, resp.content
    assert resp.json()["code"] == "AUD"
    assert_event("masters.department.created")
    listed = api(hr_admin).get(URL).json()
    assert listed["count"] == 1 and listed["results"][0]["name"] == "Audit"


def test_recruiter_cannot_create(api, recruiter, company):
    assert api(recruiter).post(URL, {"name": "X", "code": "XX"}, format="json").status_code == 403
    assert api(recruiter).get(URL).status_code == 200
