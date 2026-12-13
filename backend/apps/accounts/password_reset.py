"""Password reset by e-mailed one-time code (mobile app) – also accepts the classic uid/token link."""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from .models import PasswordResetCode, User

logger = logging.getLogger("ecosmart.accounts")


def _hash(user, code):
    return hmac.new(settings.SECRET_KEY.encode(), f"{user.pk}:{code}".encode(), hashlib.sha256).hexdigest()


def users_for_email(email):
    return User.objects.filter(email__iexact=(email or "").strip(), is_active=True)


def issue_code(user):
    """Create a new code (older unused codes of the user stop working) and e-mail it. Returns True when sent."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    minutes = settings.PASSWORD_RESET_CODE_MINUTES
    with transaction.atomic():
        PasswordResetCode.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())
        PasswordResetCode.objects.create(user=user, code_hash=_hash(user, code), expires_at=timezone.now() + timedelta(minutes=minutes))
    name = user.first_name or user.username
    text = (
        f"Hello {name},\n\n"
        f"Your ECOSMART RWANDA password reset code is: {code}\n\n"
        f"Enter it in the app with your new password. The code expires in {minutes} minutes and can be used once.\n"
        f"Username: {user.username}\n\n"
        "If you did not ask to reset your password, ignore this e-mail: your password stays unchanged.\n\n"
        "ECOSMART RWANDA"
    )
    html = (
        '<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;color:#1f2937">'
        '<h2 style="color:#15803d;margin-bottom:4px">ECOSMART RWANDA</h2>'
        f"<p>Hello {escape(name)},</p><p>Your password reset code is:</p>"
        f'<p style="font-size:32px;font-weight:bold;letter-spacing:8px;background:#f0fdf4;border:1px solid #bbf7d0;'
        f'border-radius:12px;padding:16px;text-align:center;color:#14532d">{code}</p>'
        f"<p>Enter it in the app with your new password. It expires in <b>{minutes} minutes</b> and can be used once.</p>"
        f'<p style="color:#6b7280;font-size:13px">Username: {escape(user.username)}<br>'
        "If you did not ask to reset your password, ignore this e-mail: your password stays unchanged.</p></div>"
    )
    msg = EmailMultiAlternatives("Your ECOSMART RWANDA password reset code", text, None, [user.email])
    msg.attach_alternative(html, "text/html")
    try:
        msg.send(fail_silently=False)
        return True
    except Exception as exc:  # SMTP down / wrong credentials: log it, never reveal it to the caller
        logger.error("Password reset e-mail to user %s failed: %s", user.pk, exc)
        return False


def check_code(email, code):
    """Return the user whose latest valid code matches, or raise ValueError with a user-facing message."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    now = timezone.now()
    for user in users_for_email(email):
        entry = (PasswordResetCode.objects
                 .filter(user=user, used_at__isnull=True, expires_at__gt=now).order_by("-created_at").first())
        if entry is None:
            continue
        if entry.attempts >= PasswordResetCode.MAX_ATTEMPTS:
            raise ValueError("Too many wrong attempts. Request a new code.")
        if hmac.compare_digest(entry.code_hash, _hash(user, code)):
            return user, entry
        entry.attempts += 1
        entry.save(update_fields=["attempts", "updated_at"])
    raise ValueError("Invalid or expired code.")
