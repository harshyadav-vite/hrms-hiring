"""Input shapes of the blacklist API. Business rules live in ``services``; these only check shape
and keep a bad value from reaching them as a server error."""

from __future__ import annotations

from rest_framework import serializers


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        super().__init__(allow_blank=True, trim_whitespace=False, max_length=5000, **kwargs)


class AddInputSerializer(serializers.Serializer):
    email = _Text(required=False, allow_null=True)
    phone = _Text(required=False, allow_null=True)
    # The drawer action sends the application instead of a contact: the server reads the contact.
    application_id = serializers.UUIDField(required=False)
    reason = _Text(required=False)
    note = _Text(required=False)


class ReasonInputSerializer(serializers.Serializer):
    reason = _Text(required=False)


class BulkRemoveInputSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)
    reason = _Text(required=False)
