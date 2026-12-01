"""Input shapes for the auth endpoints (CONTRACTS 8.1)."""

from rest_framework import serializers

PASSWORD_MAX = 128


class LoginInputSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=PASSWORD_MAX, trim_whitespace=False)


class PasswordChangeInputSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=PASSWORD_MAX, trim_whitespace=False)
    new_password = serializers.CharField(max_length=PASSWORD_MAX + 1, trim_whitespace=False)


class ForgotInputSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)


class ResetInputSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=200)
    new_password = serializers.CharField(max_length=PASSWORD_MAX + 1, trim_whitespace=False)
