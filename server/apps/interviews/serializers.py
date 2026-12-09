"""Input shapes of the interviews API. Business rules live in ``services``."""

from __future__ import annotations

from rest_framework import serializers


class _Text(serializers.CharField):
    """Accepts blanks and long text so the service gives the friendly field error."""

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("trim_whitespace", False)
        kwargs.setdefault("max_length", 2000)
        super().__init__(**kwargs)


class _Address(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=254, **kwargs)


MODE_CHOICES = ("in_person", "virtual")


class PlaceFields(serializers.Serializer):
    mode = serializers.ChoiceField(choices=MODE_CHOICES)
    venue = _Text(required=False, max_length=300)
    meeting_url = _Text(required=False, max_length=500)


class MailFields(serializers.Serializer):
    sender_id = serializers.UUIDField(required=False, allow_null=True)
    cc = serializers.ListField(child=_Address(), required=False, max_length=10)
    bcc = serializers.ListField(child=_Address(), required=False, max_length=10)


class ScheduleInputSerializer(PlaceFields, MailFields):
    round_no = serializers.IntegerField(min_value=1, max_value=50)
    starts_at = serializers.DateTimeField()
    duration_minutes = serializers.IntegerField(min_value=5, max_value=480, default=30)
    candidate_note = _Text(required=False, max_length=1000)


class SlotSerializer(serializers.Serializer):
    application_id = serializers.UUIDField()
    starts_at = serializers.DateTimeField()


class BulkFields(PlaceFields):
    round_no = serializers.IntegerField(min_value=1, max_value=50)
    date = serializers.DateField()
    first_slot = serializers.TimeField(input_formats=["%H:%M", "%H:%M:%S"])
    gap_minutes = serializers.IntegerField(min_value=1, max_value=1000)
    break_start = serializers.TimeField(
        input_formats=["%H:%M", "%H:%M:%S"], required=False, allow_null=True
    )
    break_end = serializers.TimeField(
        input_formats=["%H:%M", "%H:%M:%S"], required=False, allow_null=True
    )
    candidate_note = _Text(required=False, max_length=1000)
    slots = serializers.ListField(child=SlotSerializer(), required=False, max_length=5000)
    ids = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    application_ids = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False
    )
    filter = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)


class BulkScheduleInputSerializer(BulkFields, MailFields):
    pass


class BulkPreviewInputSerializer(BulkFields):
    pass


class RescheduleInputSerializer(MailFields):
    starts_at = serializers.DateTimeField(required=False)
    duration_minutes = serializers.IntegerField(min_value=5, max_value=480, required=False)
    mode = serializers.ChoiceField(choices=MODE_CHOICES, required=False)
    venue = _Text(required=False, max_length=300)
    meeting_url = _Text(required=False, max_length=500)
    candidate_note = _Text(required=False, max_length=1000)
    expected_updated_at = serializers.CharField(required=False, allow_null=True)


class ReasonInputSerializer(MailFields):
    reason = _Text()
    expected_updated_at = serializers.CharField(required=False, allow_null=True)


class ResponseInputSerializer(serializers.Serializer):
    response = serializers.ChoiceField(choices=("confirmed", "declined"))
    reason = _Text(required=False)


class DeclineInputSerializer(serializers.Serializer):
    reason = _Text()


class AttendanceInputSerializer(serializers.Serializer):
    attendance = serializers.ChoiceField(choices=("present", "absent"))


class _Loose(serializers.Field):
    """Takes any JSON scalar as sent; the service gives the friendly, coded error."""

    default_error_messages = {"invalid": "Enter a single value."}

    def to_internal_value(self, data):
        if isinstance(data, (dict, list)):
            self.fail("invalid")
        return data

    def to_representation(self, value):  # pragma: no cover - input only
        return value


class DecisionInputSerializer(serializers.Serializer):
    decision = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=20
    )
    score = _Loose(required=False, allow_null=True)
    panel_present_ids = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, max_length=50
    )
    note = _Text(required=False, allow_null=True, max_length=2000)
    change_reason = _Text(required=False, allow_null=True, max_length=500)


class SalaryInputSerializer(serializers.Serializer):
    amount = _Loose(required=False, allow_null=True)
    basis = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=20)
    note = _Text(required=False, allow_null=True, max_length=500)
    correction_reason = _Text(required=False, allow_null=True, max_length=500)
