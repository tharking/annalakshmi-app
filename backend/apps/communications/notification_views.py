"""In-app notifications API (inbox mirroring WhatsApp).

GET    me/notifications/                 list + unread_count
POST   me/notifications/read-all/        mark all read
POST   me/notifications/<id>/read/       mark one read
POST   me/notifications/<id>/action/     {action} same handler as
                                         the WhatsApp button
GET/POST me/notifications/preferences/  push on/off (inbox stays)
POST   me/push-devices/                  register Expo push token
DELETE me/push-devices/                  {expo_push_token} remove
"""
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .app_notifications import (
    _deep_link,
    perform_action,
    visible_notifications,
)
from .models import AppNotificationPreference, PushDevice


class NotificationActionSerializer(serializers.Serializer):
    action = serializers.CharField()


class PushDeviceSerializer(serializers.Serializer):
    expo_push_token = serializers.CharField(max_length=200)
    platform = serializers.CharField(
        max_length=20, required=False, allow_blank=True)


class NotificationPreferenceSerializer(serializers.Serializer):
    push_enabled = serializers.BooleanField()


def serialize(notification):
    # Rows stored before exact Signup links carry only a filter;
    # recompute so View Signup lands on the card, not the list.
    deep_link = notification.deep_link or {}
    if (deep_link.get("route") == "signups"
            and not (deep_link.get("params") or {}).get("shift_id")):
        deep_link = _deep_link(notification.kind,
                               notification.reference_type,
                               notification.reference_id)
    return {
        "id": str(notification.id),
        "kind": notification.kind,
        "title": notification.title,
        "body": notification.body,
        "actions": [
            {"action": a.get("action"), "label": a.get("label")}
            for a in notification.actions or []],
        "deep_link": deep_link,
        "program_slug": (notification.program.slug
                         if notification.program_id else None),
        "read": notification.read_at is not None,
        "actioned": notification.actioned_at is not None,
        "action_taken": notification.action_taken,
        "action_channel": notification.action_channel,
        "created_at": notification.created_at.isoformat(),
    }


class MyNotificationsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = visible_notifications(request.user)[:100]
        unread = visible_notifications(request.user).filter(
            read_at__isnull=True).count()
        return Response({
            "unread_count": unread,
            "notifications": [serialize(row) for row in rows],
        })


class MyNotificationsReadAllView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        updated = visible_notifications(request.user).filter(
            read_at__isnull=True).update(read_at=timezone.now())
        return Response({"marked_read": updated, "unread_count": 0})


class MyNotificationReadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, notification_id):
        row = visible_notifications(request.user).filter(
            pk=notification_id).first()
        if row is None:
            return Response({"detail": "Not found."}, status=404)
        if row.read_at is None:
            row.read_at = timezone.now()
            row.save(update_fields=["read_at", "updated_at"])
        return Response(serialize(row))


class MyNotificationActionView(APIView):
    serializer_class = NotificationActionSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, notification_id):
        row = visible_notifications(request.user).filter(
            pk=notification_id).first()
        if row is None:
            return Response({"detail": "Not found."}, status=404)
        action = str(request.data.get("action") or "")
        if not action:
            return Response({"detail": "action is required."},
                            status=400)
        result, already = perform_action(row, request.user, action)
        row.refresh_from_db()
        outcome = result.get("action", "")
        if outcome == "unknown_action":
            return Response(
                {"detail": "That action is not on this notification."},
                status=400)
        if outcome.startswith("ignored"):
            return Response(
                {"detail": "This is no longer available. "
                           "It may already have been handled.",
                 "result": result, "notification": serialize(row)},
                status=409)
        return Response({
            "result": result, "already_done": already,
            "notification": serialize(row)})


class MyNotificationPreferencesView(APIView):
    serializer_class = NotificationPreferenceSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        pref = AppNotificationPreference.objects.filter(
            user=request.user).first()
        return Response({
            "push_enabled": pref.push_enabled if pref else True})

    def post(self, request):
        enabled = request.data.get("push_enabled")
        if not isinstance(enabled, bool):
            return Response(
                {"detail": "push_enabled must be true or false."},
                status=400)
        pref, _ = AppNotificationPreference.objects.update_or_create(
            user=request.user, defaults={"push_enabled": enabled})
        return Response({"push_enabled": pref.push_enabled})


class MyPushDevicesView(APIView):
    serializer_class = PushDeviceSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request):
        token = str(request.data.get("expo_push_token") or "").strip()
        if not token.startswith("ExponentPushToken["):
            return Response(
                {"detail": "A valid Expo push token is required."},
                status=400)
        # Shared phone: token moves to whoever signed in last.
        device, _ = PushDevice.objects.update_or_create(
            expo_push_token=token,
            defaults={
                "user": request.user,
                "platform": str(request.data.get("platform") or "")[:20],
                "enabled": True,
                "last_seen_at": timezone.now(),
            })
        return Response({"registered": True,
                         "platform": device.platform})

    def delete(self, request):
        token = str(request.data.get("expo_push_token") or "").strip()
        deleted, _ = PushDevice.objects.filter(
            user=request.user, expo_push_token=token).delete()
        return Response({"removed": bool(deleted)})
