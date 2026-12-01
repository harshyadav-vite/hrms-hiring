from rest_framework import serializers


class SettingsInputSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True, max_length=300)
    legal_name = serializers.CharField(required=False, allow_blank=True, max_length=400)
    address = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    code = serializers.CharField(required=False, allow_blank=True, max_length=40)
    brand_tokens = serializers.DictField(required=False)
    declaration_text = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class DomainsInputSerializer(serializers.Serializer):
    domains = serializers.ListField(child=serializers.CharField(max_length=300), max_length=100)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class OriginsInputSerializer(serializers.Serializer):
    origins = serializers.ListField(child=serializers.CharField(max_length=400), max_length=200)
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class SmtpBlockSerializer(serializers.Serializer):
    host = serializers.CharField(max_length=253)
    port = serializers.IntegerField(min_value=1, max_value=65535)
    security = serializers.ChoiceField(choices=["starttls", "ssl"])
    username = serializers.CharField(required=False, allow_blank=True, max_length=254, default="")
    password = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=512, trim_whitespace=False
    )


class ImapBlockSerializer(SmtpBlockSerializer):
    sent_folder = serializers.CharField(
        required=False, allow_blank=True, max_length=100, default="Sent"
    )


class SmtpInputSerializer(serializers.Serializer):
    smtp = SmtpBlockSerializer()
    imap = ImapBlockSerializer()
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class SenderCreateSerializer(serializers.Serializer):
    from_name = serializers.CharField(max_length=300)
    from_email = serializers.CharField(max_length=400)
    login_username = serializers.CharField(required=False, allow_blank=True, max_length=300)
    login_password = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=600, trim_whitespace=False
    )


class SenderUpdateSerializer(serializers.Serializer):
    from_name = serializers.CharField(required=False, max_length=300)
    from_email = serializers.CharField(required=False, max_length=400)
    login_username = serializers.CharField(required=False, allow_blank=True, max_length=300)
    login_password = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=600, trim_whitespace=False
    )
    expected_updated_at = serializers.DateTimeField(required=False, allow_null=True)


class DeactivateSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)
