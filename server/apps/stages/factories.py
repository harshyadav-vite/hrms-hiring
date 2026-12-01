"""Factories for custom stages and stage templates."""

from __future__ import annotations

import factory
from factory.django import DjangoModelFactory

from apps.requisitions.factories import CompanyFactory
from apps.stages.models import PipelineStage, StageTemplate, StageTemplateItem


class PipelineStageFactory(DjangoModelFactory):
    class Meta:
        model = PipelineStage

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Custom stage {n}")
    position = factory.Sequence(lambda n: n)


class StageTemplateFactory(DjangoModelFactory):
    class Meta:
        model = StageTemplate

    company = factory.SubFactory(CompanyFactory)
    name = factory.Sequence(lambda n: f"Template {n}")
    is_default = False


class StageTemplateItemFactory(DjangoModelFactory):
    class Meta:
        model = StageTemplateItem

    template = factory.SubFactory(StageTemplateFactory)
    stage = factory.SubFactory(
        PipelineStageFactory, company=factory.SelfAttribute("..template.company")
    )
    position = factory.Sequence(lambda n: n + 1)
