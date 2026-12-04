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


def make_template(company, *entries, name: str | None = None, default: bool = True, **kwargs):
    """A template of ``company`` whose custom stages are ``entries`` (``PipelineStage`` rows) in
    order, placed after Applied: ``applied, <stages...>, screening, shortlisted``. Pass
    ``default=False``
    for a template a job must pick explicitly. For other layouts build the items yourself with
    ``position`` = the index in the full list."""
    template = StageTemplateFactory(
        company=company, is_default=default, **({"name": name} if name else {}), **kwargs
    )
    for index, stage in enumerate(entries, start=1):
        StageTemplateItemFactory(template=template, stage=stage, position=index)
    return template
