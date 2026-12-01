from __future__ import annotations

from django.db import models

from core.base_models import BaseModel


class ImportBatch(BaseModel):
    """One validated upload. Re-validating the same file returns the same batch (idempotent)."""

    STATE_VALIDATED = "validated"
    STATE_COMMITTED = "committed"

    company = models.ForeignKey(
        "companies.Company", null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )  # null for global-scope imports
    entity = models.CharField(max_length=60)
    filename = models.CharField(max_length=255, blank=True, default="")
    checksum = models.CharField(max_length=64)
    state = models.CharField(
        max_length=10,
        choices=[(STATE_VALIDATED, "Validated"), (STATE_COMMITTED, "Committed")],
        default=STATE_VALIDATED,
    )
    rows = models.JSONField(default=list)  # [{index, status, values, errors, id}]
    counts = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "entity", "checksum", "created_by"],
                name="importbatch_unique_file",
                nulls_distinct=False,
            ),
        ]
