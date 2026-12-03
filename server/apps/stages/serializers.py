"""Input shapes of the stages API. Business rules live in ``services``."""

from __future__ import annotations

from rest_framework import serializers


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("max_length", 500)
        super().__init__(**kwargs)


class StageCreateSerializer(serializers.Serializer):
    name = _Text(required=False)
    candidate_label = _Text(required=False)
    position = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=1000
    )


class StageUpdateSerializer(StageCreateSerializer):
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class TemplateCreateSerializer(serializers.Serializer):
    name = _Text(required=False)
    entries = serializers.ListField(child=serializers.CharField(max_length=80), max_length=60)
    is_default = serializers.BooleanField(required=False, default=False)


class TemplateUpdateSerializer(serializers.Serializer):
    name = _Text(required=False)
    entries = serializers.ListField(
        child=serializers.CharField(max_length=80), max_length=60, required=False
    )
    is_default = serializers.BooleanField(required=False)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class JobTemplateSerializer(serializers.Serializer):
    stage_template_id = serializers.UUIDField(allow_null=True)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)
