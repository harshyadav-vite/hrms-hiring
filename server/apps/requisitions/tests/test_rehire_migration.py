"""Migration requisitions/0002_rehire: forward adds the fields; reverse turns rehire rows into
new roles with the former employee blanked, so the old constraint can come back."""

from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.requisitions.factories import RequisitionFactory

BEFORE = [("requisitions", "0001_initial")]
AFTER = [("requisitions", "0002_rehire")]


@pytest.mark.django_db(transaction=True)
def test_reverse_converts_rehire_rows_and_forward_again_works():
    rehire = RequisitionFactory(
        reason="rehire", former_employee_name="Asha Verma", former_employee_id="VT-0412"
    )
    other = RequisitionFactory(reason="new_role")
    executor = MigrationExecutor(connection)
    executor.migrate(BEFORE)  # would fail on the old constraint without the data step
    old_apps = MigrationExecutor(connection).loader.project_state(BEFORE).apps
    old = old_apps.get_model("requisitions", "Requisition")
    row = old.objects.get(pk=rehire.pk)
    assert row.reason == "new_role"
    assert not hasattr(row, "former_employee_name")  # the personal data is gone with the columns
    assert old.objects.get(pk=other.pk).reason == "new_role"
    # and forward again: the columns come back empty and the constraint holds
    MigrationExecutor(connection).migrate(AFTER)
    new_apps = MigrationExecutor(connection).loader.project_state(AFTER).apps
    new = new_apps.get_model("requisitions", "Requisition")
    assert new.objects.get(pk=rehire.pk).former_employee_name == ""
    assert new.objects.get(pk=rehire.pk).reason == "new_role"
