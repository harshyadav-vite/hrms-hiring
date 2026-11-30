"""Root pytest configuration: the shared harness (CONTRACTS section 4.25).

Every test file uses these fixtures, so later units copy the style:

    def test_something(api, hr_admin, company):
        resp = api(hr_admin).post(f"/api/v1/c/{company.slug}/...", {...})
"""

pytest_plugins = ["core.testing.fixtures"]
