"""Input shapes of the pipeline API. Business rules live in ``services``."""

from __future__ import annotations

from rest_framework import serializers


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


class SelectionSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)


class MoveInputSerializer(serializers.Serializer):
    to_stage = serializers.CharField(max_length=80)


class RejectFieldsSerializer(serializers.Serializer):
    rejection_reason_id = serializers.UUIDField()
    comment = _Text(required=False)
    send_email = serializers.BooleanField(required=False, default=False)
    sender_id = serializers.UUIDField(required=False, allow_null=True)
    cc = serializers.ListField(child=_Address(), required=False, max_length=10)
    bcc = serializers.ListField(child=_Address(), required=False, max_length=10)


class RestoreInputSerializer(serializers.Serializer):
    reason = _Text()


class UnmaskInputSerializer(serializers.Serializer):
    reason = _Text(max_length=2000)


class NoteInputSerializer(serializers.Serializer):
    body = _Text()


class TagInputSerializer(serializers.Serializer):
    name = _Text(max_length=500)


class BulkMoveInputSerializer(SelectionSerializer):
    to_stage = serializers.CharField(max_length=80)


class BulkRejectInputSerializer(SelectionSerializer, RejectFieldsSerializer):
    pass


class BulkTagInputSerializer(SelectionSerializer):
    name = _Text(max_length=500)


class TagRenameInputSerializer(serializers.Serializer):
    name = _Text(max_length=500)


class TagMergeInputSerializer(serializers.Serializer):
    target_id = serializers.UUIDField()


class TagReasonInputSerializer(serializers.Serializer):
    reason = _Text(max_length=2000)
