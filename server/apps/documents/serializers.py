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


# --- document requests (U22) ---


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("max_length", 6000)
        super().__init__(**kwargs)


class _Address(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=254, **kwargs)


class SendFieldsSerializer(serializers.Serializer):
    sender_id = serializers.UUIDField(required=False, allow_null=True)
    cc = serializers.ListField(child=_Address(), required=False, max_length=10)
    bcc = serializers.ListField(child=_Address(), required=False, max_length=10)


class RequestInputSerializer(SendFieldsSerializer):
    schema = serializers.JSONField(required=False)
    due_date = serializers.DateField(required=False, allow_null=True)


class BulkRequestInputSerializer(SendFieldsSerializer):
    ids = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=500
    )
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)
    due_date = serializers.DateField(required=False, allow_null=True)


class ReasonInputSerializer(serializers.Serializer):
    reason = _Text(max_length=2000)
