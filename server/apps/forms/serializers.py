"""Input shapes of the forms API (shape only; business rules are in services)."""

from rest_framework import serializers


class DraftInputSerializer(serializers.Serializer):
    schema = serializers.JSONField()
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class FromTemplateInputSerializer(serializers.Serializer):
    template_id = serializers.UUIDField()
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class TemplateInputSerializer(serializers.Serializer):
    name = serializers.CharField(allow_blank=True, trim_whitespace=False, max_length=2000)
    schema = serializers.JSONField()


class ImportKindSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["application", "checklist"], default="application")
