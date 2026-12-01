"""Input shapes for the users admin API."""

from rest_framework import serializers

from apps.accounts.serializers import PASSWORD_MAX


class CompanyAccessSerializer(serializers.Serializer):
    slug = serializers.SlugField(max_length=50)
    roles = serializers.ListField(
        child=serializers.CharField(max_length=32), allow_empty=False, max_length=8
    )
    department_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list, max_length=200
    )
    is_default = serializers.BooleanField(required=False, default=False)


class CompaniesInputSerializer(serializers.Serializer):
    companies = CompanyAccessSerializer(many=True, allow_empty=True, max_length=50)


class UserCreateInputSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254)
    employee_id = serializers.CharField(max_length=40)
    initial_password = serializers.CharField(max_length=PASSWORD_MAX + 1, trim_whitespace=False)
    is_technical_admin = serializers.BooleanField(required=False, default=False)
    companies = CompanyAccessSerializer(many=True, required=False, max_length=50)


class UserUpdateInputSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=200, required=False)
    email = serializers.EmailField(max_length=254, required=False)
    employee_id = serializers.CharField(max_length=40, required=False)
    is_technical_admin = serializers.BooleanField(required=False)
    expected_updated_at = serializers.DateTimeField(required=False)


class DeactivateInputSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=3, max_length=500)
    expected_updated_at = serializers.DateTimeField(required=False)


class ReactivateInputSerializer(serializers.Serializer):
    expected_updated_at = serializers.DateTimeField(required=False)


class ResetPasswordInputSerializer(serializers.Serializer):
    temporary_password = serializers.CharField(max_length=PASSWORD_MAX + 1, trim_whitespace=False)
