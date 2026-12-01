from rest_framework import serializers

from apps.notifications.types import NOTIFICATION_TYPES


class PreferenceItemSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=sorted(NOTIFICATION_TYPES))
    email = serializers.BooleanField()


class PreferencesInputSerializer(serializers.Serializer):
    preferences = PreferenceItemSerializer(many=True)
