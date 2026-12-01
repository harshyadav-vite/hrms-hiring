import pytest
from django.db import IntegrityError, connection, transaction

from apps.requisitions.factories import CompanyFactory
from apps.stages.factories import (
    PipelineStageFactory,
    StageTemplateFactory,
    StageTemplateItemFactory,
)

pytestmark = pytest.mark.django_db


def test_stage_names_unique_per_company():
    company = CompanyFactory()
    PipelineStageFactory(company=company, name="Phone screen")
    PipelineStageFactory(company=CompanyFactory(), name="Phone screen")
    with pytest.raises(IntegrityError), transaction.atomic():
        PipelineStageFactory(company=company, name="Phone screen")
    with pytest.raises(IntegrityError), transaction.atomic():
        PipelineStageFactory(name="")


def test_one_default_template_per_company():
    company = CompanyFactory()
    StageTemplateFactory(company=company, is_default=True)
    StageTemplateFactory(company=company, is_default=False)
    StageTemplateFactory(company=CompanyFactory(), is_default=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        StageTemplateFactory(company=company, is_default=True)


def test_template_items_are_ordered_and_unique():
    template = StageTemplateFactory()
    s1 = PipelineStageFactory(company=template.company)
    s2 = PipelineStageFactory(company=template.company)
    StageTemplateItemFactory(template=template, stage=s1, position=1)
    StageTemplateItemFactory(template=template, stage=s2, position=2)
    assert list(template.stages.all()) == [s1, s2]
    with pytest.raises(IntegrityError), transaction.atomic():
        StageTemplateItemFactory(template=template, stage=s1, position=3)
    with pytest.raises(IntegrityError), transaction.atomic():
        StageTemplateItemFactory(
            template=template, stage=PipelineStageFactory(company=template.company), position=1
        )
        connection.check_constraints()  # the position constraint is deferred to commit


def test_positions_can_be_swapped_inside_one_transaction():
    template = StageTemplateFactory()
    a = StageTemplateItemFactory(template=template, position=1)
    b = StageTemplateItemFactory(template=template, position=2)
    with transaction.atomic():
        a.position, b.position = 2, 1
        a.save()
        b.save()
    a.refresh_from_db()
    assert a.position == 2
