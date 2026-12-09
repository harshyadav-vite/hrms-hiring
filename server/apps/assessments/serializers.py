"""Input shapes of the score endpoints (U26). Business rules live in ``scoring``."""

from __future__ import annotations

from rest_framework import serializers

from apps.assessments.scoring import MAX_GRID_ROWS, Entry


class _Marks(serializers.JSONField):
    """Any JSON scalar: the service gives the friendly one-decimal / range messages."""


def to_entry(data: dict) -> Entry:
    return Entry(
        attended=data["attended"],
        marks=data.get("marks"),
        set_label=data.get("set_label") or "",
        remark=data.get("remark") or "",
        correction_reason=data.get("correction_reason") or "",
        expected_revision=data.get("expected_revision"),
    )


class ScoreInputSerializer(serializers.Serializer):
    attended = serializers.BooleanField(default=True)
    marks = _Marks(required=False, allow_null=True)
    set_label = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=200, trim_whitespace=False
    )
    remark = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=5000, trim_whitespace=False
    )
    correction_reason = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=5000, trim_whitespace=False
    )
    expected_revision = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def entry(self) -> Entry:
        return to_entry(self.validated_data)


class GridRowSerializer(ScoreInputSerializer):
    application_id = serializers.UUIDField()


class GridInputSerializer(serializers.Serializer):
    rows = GridRowSerializer(many=True, allow_empty=False, max_length=MAX_GRID_ROWS)
