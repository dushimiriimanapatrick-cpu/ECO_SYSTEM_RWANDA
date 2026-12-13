"""Firebase Cloud Messaging delivery.

FCM is used only when ``FCM_CREDENTIALS_FILE`` points to a Firebase service-account
JSON file *on the server* and the optional ``firebase-admin`` package is installed.
Otherwise every push returns ``NOT_CONFIGURED``: nothing is faked as "sent".
"""
import logging

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger("ecosmart.fcm")
_app = None
_init_failed = False


def _get_app():
    global _app, _init_failed
    if _app is not None or _init_failed:
        return _app
    if not settings.FCM_ENABLED:
        return None
    try:
        import firebase_admin
        from firebase_admin import credentials

        _app = firebase_admin.initialize_app(credentials.Certificate(settings.FCM_CREDENTIALS_FILE))
    except Exception as exc:
        _init_failed = True
        logger.error("FCM initialisation failed: %s", exc)
    return _app


def send_to_user(user, notification):
    app = _get_app()
    if app is None:
        return "NOT_CONFIGURED"
    tokens = list(user.push_tokens.filter(is_active=True))
    if not tokens:
        return "NO_TOKEN"
    from firebase_admin import messaging

    sent = 0
    for token in tokens:
        message = messaging.Message(
            token=token.token,
            notification=messaging.Notification(title=notification.title, body=notification.message),
            data={
                "notification_id": str(notification.pk),
                "category": notification.category,
                "collection_request_id": str(notification.related_collection_request_id or ""),
                "main_bin_request_id": str(notification.related_main_bin_request_id or ""),
            },
            android=messaging.AndroidConfig(priority="high"),
        )
        try:
            messaging.send(message, app=app)
            token.last_used_at = timezone.now()
            token.save(update_fields=["last_used_at"])
            sent += 1
        except Exception as exc:
            logger.warning("FCM send failed for token %s: %s", token.pk, exc)
            if "registration-token-not-registered" in str(exc).lower() or "not found" in str(exc).lower():
                token.is_active = False
                token.save(update_fields=["is_active"])
    return "SENT" if sent else "FAILED"
