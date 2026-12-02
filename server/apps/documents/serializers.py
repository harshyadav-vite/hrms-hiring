"""Input shapes of the checklist API (shape only; business rules are in services)."""

from rest_framework import serializers


class ChecklistInputSerializer(serializers.Serializer):
    schema = serializers.JSONField()
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class TemplateInputSerializer(serializers.Serializer):
    name = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=2000)
    schema = serializers.JSONField()


class TemplateUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False, max_length=2000
    )
    schema = serializers.JSONField(required=False)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)
