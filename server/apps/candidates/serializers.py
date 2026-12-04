"""Input serializers of the public candidate endpoints (shape only; rules live in services)."""

from __future__ import annotations

from rest_framework import serializers

PURPOSES = ("apply", "status")


class OtpSendInputSerializer(serializers.Serializer):
    purpose = serializers.ChoiceField(choices=PURPOSES)
    # purpose "apply": the typed email and the job being applied to
    email = serializers.CharField(max_length=254, required=False, allow_blank=True)
    job_id = serializers.UUIDField(required=False)
    # optional, lets the phone be screened against the blacklist before any code goes out (K03)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    # purpose "status": the raw status token from the link; the code goes to the application's email
    token = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs["purpose"] == "apply":
            if not (attrs.get("email") or "").strip():
                raise serializers.ValidationError({"email": ["Enter your email address."]})
            if "job_id" not in attrs:
                raise serializers.ValidationError({"job_id": ["Required."]})
        elif not (attrs.get("token") or "").strip():
            raise serializers.ValidationError({"token": ["Required."]})
        return attrs


class OtpVerifyInputSerializer(OtpSendInputSerializer):
    code = serializers.CharField(max_length=12)


class ApplyInputSerializer(serializers.Serializer):
    """``POST /public/jobs/<id>/apply``. ``answers`` is checked by the form engine, not here."""

    form_token = serializers.CharField(max_length=2000)
    answers = serializers.DictField(child=serializers.JSONField(), allow_empty=True)
    website = serializers.CharField(required=False, allow_blank=True, default="")  # honeypot
    whatsapp_opt_in = serializers.BooleanField(required=False, default=False)

    def validate_answers(self, value):
        if len(value) > 300:
            raise serializers.ValidationError("Too many answers.")
        return value
