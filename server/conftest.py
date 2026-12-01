"""Root pytest configuration: the shared harness (CONTRACTS section 4.25).

Every test file uses these fixtures, so later units copy the style:

    def test_something(api, hr_admin, company):
        resp = api(hr_admin).post(f"/api/v1/c/{company.slug}/...", {...})
"""

# apps.applications.factories adds the ``full_pipeline`` fixture (CONTRACTS 12.2, U06).
pytest_plugins = ["core.testing.fixtures", "apps.applications.factories"]
