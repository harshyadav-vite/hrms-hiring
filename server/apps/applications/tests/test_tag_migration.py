"""Migration ``applications/0003_tag_admin`` (U56 C1): case-duplicates merge, names turn
case-insensitively unique. The test walks the real migration back to 0002, plants duplicates with
the old case-sensitive constraint, and migrates forward again."""

import importlib

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from apps.applications.factories import ApplicationFactory, TagFactory
from apps.applications.models import ApplicationTag, Tag
from apps.requisitions.factories import CompanyFactory
from core.models import Event

pytestmark = pytest.mark.django_db(transaction=True)


BEFORE = [("applications", "0002_status_token_enc")]
AFTER = [("applications", "0003_tag_admin")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state(targets).apps


@pytest.fixture
def at_0002():
    """Schema at 0002 for the test; the latest schema comes back afterwards."""
    old_apps = _migrate(BEFORE)
    yield old_apps
    _migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


def _plant(old_apps, company, name, application_ids):
    OldTag = old_apps.get_model("applications", "Tag")
    OldLink = old_apps.get_model("applications", "ApplicationTag")
    tag = OldTag.objects.create(company_id=company.pk, name=name)
    for application_id in application_ids:
        OldLink.objects.create(application_id=application_id, tag_id=tag.pk)
    return tag.pk


def test_case_duplicates_merge_into_the_oldest_with_one_event_each(at_0002):
    company = CompanyFactory()
    other = CompanyFactory()
    a1, a2, a3 = (ApplicationFactory(job_post__company=company) for _ in range(3))
    b1 = ApplicationFactory(job_post__company=other)

    oldest = _plant(at_0002, company, "Keen", [a1.pk])
    second = _plant(at_0002, company, "keen", [a1.pk, a2.pk])  # a1 would double
    third = _plant(at_0002, company, "KEEN", [a3.pk])
    distinct = _plant(at_0002, company, "Keen Plus", [a1.pk])
    foreign = _plant(at_0002, other, "keen", [b1.pk])

    _migrate(AFTER)

    names = sorted(Tag.objects.filter(company=company).values_list("name", flat=True))
    assert names == ["KEEN (merged 3)", "Keen", "Keen Plus", "keen (merged 2)"]
    keeper = Tag.objects.get(pk=oldest)
    assert set(keeper.application_tags.values_list("application_id", flat=True)) == {
        a1.pk,
        a2.pk,
        a3.pk,
    }
    assert ApplicationTag.objects.filter(application_id=a1.pk).count() == 2  # Keen + Keen Plus
    # Nothing is deleted: the duplicates stay as switched-off rows pointing at the oldest tag, so
    # old events and saved ?tags=<id> filters still resolve.
    for pk, new_name in ((second, "keen (merged 2)"), (third, "KEEN (merged 3)")):
        old = Tag.objects.get(pk=pk)
        assert old.name == new_name and old.status == "inactive"
        assert old.merged_into_id == oldest and old.deactivated_at is not None
        assert old.application_tags.count() == 0
    # Other company and the differently named tag are untouched; new fields have defaults.
    assert Tag.objects.get(pk=foreign).name == "keen"
    assert Tag.objects.get(pk=distinct).status == "active"
    assert keeper.merged_into_id is None and keeper.deactivated_at is None

    events = Event.objects.filter(
        event_type="applications.tag.merged", company_id=company.pk
    ).order_by("occurred_at")
    assert events.count() == 2
    by_source = {e.payload["sourceId"]: e for e in events}
    assert set(by_source) == {str(second), str(third)}
    assert by_source[str(second)].payload["renamedTo"] == "keen (merged 2)"
    assert by_source[str(second)].payload["source"] == "keen"
    assert by_source[str(second)].payload["moved"] == 1
    assert by_source[str(second)].payload["dropped"] == 1
    assert by_source[str(third)].payload["moved"] == 1
    assert all(e.subject_id == oldest and e.company_id == company.pk for e in events)


def test_names_are_case_insensitively_unique_afterwards():
    company = CompanyFactory()
    other = CompanyFactory()
    TagFactory(company=company, name="Strong fit")
    with pytest.raises(IntegrityError), transaction.atomic():
        TagFactory(company=company, name="STRONG FIT")
    TagFactory(company=other, name="strong fit")  # another company may use it


def test_the_data_step_runs_twice_without_effect():
    company = CompanyFactory()
    app = ApplicationFactory(job_post__company=company)
    tag = TagFactory(company=company, name="Once")
    ApplicationTag.objects.create(application=app, tag=tag)
    module = importlib.import_module("apps.applications.migrations.0003_tag_admin")
    from django.apps import apps as live_apps

    before_events = Event.objects.filter(
        event_type="applications.tag.merged", company_id=company.pk
    ).count()
    with connection.schema_editor() as editor:
        module.merge_case_duplicates(live_apps, editor)
        module.merge_case_duplicates(live_apps, editor)
    assert Tag.objects.filter(company=company).count() == 1
    assert ApplicationTag.objects.filter(tag=tag).count() == 1
    assert (
        Event.objects.filter(event_type="applications.tag.merged", company_id=company.pk).count()
        == before_events
    )


def test_a_tag_cannot_be_merged_into_itself_at_the_database():
    tag = TagFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        Tag.objects.filter(pk=tag.pk).update(merged_into=tag)


def test_a_long_name_and_a_taken_suffix_still_get_a_unique_merged_name(at_0002):
    company = CompanyFactory()
    long_name = "L" * 60
    keeper = _plant(at_0002, company, long_name, [])
    dup = _plant(at_0002, company, long_name.lower(), [])
    _plant(at_0002, company, "l" * 49 + " (merged 2)"[:11], [])  # collides with the first choice

    _migrate(AFTER)

    renamed = Tag.objects.get(pk=dup)
    assert len(renamed.name) <= 60 and renamed.name.lower().endswith(")")
    assert renamed.merged_into_id == keeper and renamed.status == "inactive"
    lowered = [
        n.lower() for n in Tag.objects.filter(company=company).values_list("name", flat=True)
    ]
    assert len(lowered) == len(set(lowered))
