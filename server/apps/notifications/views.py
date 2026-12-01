"""The five global notification endpoints (CONTRACTS section 4.17); a user sees only their own."""

from __future__ import annotations

from django.utils import timezone
from rest_framework.response import Response

from apps.notifications import selectors
from apps.notifications.models import Notification, NotificationPreference
from apps.notifications.serializers import PreferencesInputSerializer
from core.errors import NotFound
from core.filters import FilterSpec, apply_filters
from core.pagination import paginate
from core.views import GlobalAPIView

SPEC = FilterSpec(sort={"created": "created_at"}, default_sort="-created_at")


class NotificationListView(GlobalAPIView):
    def get(self, request):
        unread = request.query_params.get("unread", "").lower() == "true"
        qs = apply_filters(
            selectors.notifications_for(request.user, unread=unread), request.query_params, SPEC
        )
        return Response(
            paginate(qs, request.query_params, to_payload=selectors.notification_payload)
        )


class UnreadCountView(GlobalAPIView):
    def get(self, request):
        return Response({"count": selectors.unread_count(request.user)})


class MarkReadView(GlobalAPIView):
    def post(self, request, id):
        note = Notification.objects.filter(pk=id, user=request.user).first()
        if note is None:
            raise NotFound("We could not find that notification.")
        if note.read_at is None:
            Notification.objects.filter(pk=note.pk, read_at__isnull=True).update(
                read_at=timezone.now()
            )
        return Response(status=204)


class MarkAllReadView(GlobalAPIView):
    def post(self, request):
        updated = Notification.objects.filter(user=request.user, read_at__isnull=True).update(
            read_at=timezone.now()
        )
        return Response({"updated": updated})


class PreferencesView(GlobalAPIView):
    def get(self, request):
        return Response(selectors.preferences_payload(request.user))

    def put(self, request):
        data = PreferencesInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        for item in data.validated_data["preferences"]:
            NotificationPreference.objects.update_or_create(
                user=request.user, type=item["type"], defaults={"email": item["email"]}
            )
        return Response(selectors.preferences_payload(request.user))
