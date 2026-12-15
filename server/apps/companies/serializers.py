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


# --- New company wizard (U41): explicit fields only, no status, set-up or logo inputs ---


class BrandingInputSerializer(serializers.Serializer):
    source = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=60)
    brand_tokens = serializers.DictField(required=False)


class MasterChoiceInputSerializer(serializers.Serializer):
    kind = serializers.CharField(max_length=40)
    mode = serializers.CharField(max_length=20)
    source = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=60)


class CopyOptionInputSerializer(serializers.Serializer):
    mode = serializers.CharField(max_length=20)
    source = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=60)


class MemberInputSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    roles = serializers.ListField(child=serializers.CharField(max_length=32), max_length=8)


class CreateCompanyInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=300)
    legal_name = serializers.CharField(required=False, allow_blank=True, max_length=400)
    slug = serializers.CharField(max_length=100)
    code = serializers.CharField(max_length=40)
    address = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    declaration_text = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    allowed_email_domains = serializers.ListField(
        child=serializers.CharField(max_length=300), required=False, max_length=100
    )
    allowed_origins = serializers.ListField(
        child=serializers.CharField(max_length=400), required=False, max_length=200
    )
    branding = BrandingInputSerializer(required=False)
    masters = MasterChoiceInputSerializer(many=True, required=False, max_length=40)
    stages = CopyOptionInputSerializer(required=False)
    email_templates = CopyOptionInputSerializer(required=False)
    offer_templates = CopyOptionInputSerializer(required=False)
    members = MemberInputSerializer(many=True, required=False, max_length=50)


class DeactivateCompanySerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=5, max_length=500, trim_whitespace=True)
