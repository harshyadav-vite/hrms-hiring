"""Custom pipeline sub-stages (H01) and stage templates. Screens are U23."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.base_models import BaseModel, CompanyOwned


class PipelineStage(BaseModel, CompanyOwned):
    """A custom sub-stage between Applied and Interview. An application's ``stage`` is
    ``custom:<this id>``. pii: none."""

    name = models.CharField(max_length=120)
    candidate_label = models.CharField(max_length=60, default="Under review")
    position = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="pipelinestage_unique_name"),
            models.CheckConstraint(condition=~Q(name=""), name="pipelinestage_name_not_blank"),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class StageTemplate(BaseModel, CompanyOwned):
    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False)
    # Adds the "Workman onboarding" step after Hired (a stub for now: the board shows it as under
    # development). Set only from the backend (``manage.py seed_pipeline_templates``); the template
    # API neither shows a switch for it nor accepts it. See hrms-workman_integration plan 3.1.
    workman_onboarding = models.BooleanField(default=False, db_default=False)
    stages = models.ManyToManyField(
        PipelineStage, through="StageTemplateItem", related_name="templates"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="stagetemplate_unique_name"),
            models.UniqueConstraint(  # one default per company
                fields=["company"],
                condition=Q(is_default=True),
                name="stagetemplate_one_default_per_company",
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class StageTemplateItem(BaseModel):
    template = models.ForeignKey(StageTemplate, on_delete=models.RESTRICT, related_name="items")
    stage = models.ForeignKey(PipelineStage, on_delete=models.RESTRICT, related_name="+")
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["template", "stage"], name="stagetemplateitem_unique_stage"
            ),
            models.UniqueConstraint(  # deferred so two items can swap positions in one transaction
                fields=["template", "position"],
                name="stagetemplateitem_unique_position",
                deferrable=models.Deferrable.DEFERRED,
            ),
        ]
