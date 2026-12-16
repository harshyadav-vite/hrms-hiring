"""Input shapes of the jobs API. Business rules live in the services; these only check shape."""

from __future__ import annotations

from rest_framework import serializers


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("max_length", 100_000)
        super().__init__(trim_whitespace=False, **kwargs)


class ExperienceSerializer(serializers.Serializer):
    years = serializers.IntegerField()
    months = serializers.IntegerField()


class RoundSerializer(serializers.Serializer):
    no = serializers.IntegerField(required=False)
    name = _Text(max_length=200)


class StampedSerializer(serializers.Serializer):
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class JobCreateSerializer(serializers.Serializer):
    requisition_id = serializers.UUIDField()
    title = _Text(required=False, max_length=400)
    openings = serializers.IntegerField(required=False)


class JobDetailsSerializer(StampedSerializer):
    title = _Text(required=False, max_length=400)
    slug = _Text(required=False, max_length=200)
    requisition_id = serializers.UUIDField(required=False)
    location_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=100
    )
    employment_type_id = serializers.UUIDField(required=False, allow_null=True)
    exp_min = ExperienceSerializer(required=False)
    exp_max = ExperienceSerializer(required=False, allow_null=True)
    openings = serializers.IntegerField(required=False)
    salary_min = serializers.IntegerField(required=False, allow_null=True)
    salary_max = serializers.IntegerField(required=False, allow_null=True)
    show_salary = serializers.BooleanField(required=False)
    description = _Text(required=False)
    responsibilities = _Text(required=False)
    requirements = _Text(required=False)
    skills = serializers.ListField(child=_Text(max_length=500), required=False, max_length=200)
    hiring_manager_id = serializers.UUIDField(required=False, allow_null=True)
    recruiter_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=100
    )
    closing_date = serializers.DateField(required=False, allow_null=True)


class JobSettingsSerializer(StampedSerializer):
    default_sender_id = serializers.UUIDField(required=False, allow_null=True)
    visibility = serializers.ChoiceField(
        choices=["public", "link_only", "internal"], required=False
    )
    one_application_per_email = serializers.BooleanField(required=False)
    confirmation_message = _Text(required=False, max_length=10_000)


class JobPanelSerializer(StampedSerializer):
    panel_ids = serializers.ListField(child=serializers.UUIDField(), max_length=200)
    score_max = serializers.DecimalField(max_digits=8, decimal_places=3)
    rounds = serializers.ListField(child=RoundSerializer(), max_length=50)


class ActionSerializer(serializers.Serializer):
    comment = _Text(required=False, max_length=5000)
    closing_date = serializers.DateField(required=False, allow_null=True)


class BulkJobsSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)


def changes_of(serializer: serializers.Serializer) -> dict:
    """The fields the client actually sent (partial update), without the concurrency stamp."""
    data = dict(serializer.validated_data)
    data.pop("expected_updated_at", None)
    return data


class RehireDefaultsSerializer(StampedSerializer):
    """PUT replaces all three values (explicit fields only). An id the company does not own is
    judged by the service (400)."""

    stage_template_id = serializers.UUIDField(allow_null=True)
    form_template_id = serializers.UUIDField(allow_null=True)
    visibility = serializers.ChoiceField(choices=["public", "link_only", "internal"])
