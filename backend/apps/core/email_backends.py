"""Django e-mail backend that sends through Brevo's transactional e-mail HTTP API.

HTTPS instead of SMTP: Render's free web services block outgoing SMTP ports, port 443 is always open.
Enabled automatically when BREVO_API_KEY is set (see config/settings.py). Needs no extra package.
"""
import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger("ecosmart.email")

BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


def _contact(address):
    name, email = parseaddr(address)
    return {"email": email, "name": name} if name else {"email": email}


class BrevoEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, api_key=None, timeout=None, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = api_key or getattr(settings, "BREVO_API_KEY", "")
        self.timeout = timeout or getattr(settings, "EMAIL_TIMEOUT", 20)

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            try:
                self._send(message)
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
        return sent

    def _send(self, message):
        recipients = message.recipients()
        if not recipients:
            return
        payload = {
            "sender": _contact(message.from_email or settings.DEFAULT_FROM_EMAIL),
            "to": [_contact(a) for a in message.to] or [_contact(a) for a in recipients],
            "subject": message.subject,
            "textContent": message.body or " ",
        }
        if message.cc:
            payload["cc"] = [_contact(a) for a in message.cc]
        if message.bcc:
            payload["bcc"] = [_contact(a) for a in message.bcc]
        if message.reply_to:
            payload["replyTo"] = _contact(message.reply_to[0])
        for content, mimetype in getattr(message, "alternatives", []) or []:
            if mimetype == "text/html":
                payload["htmlContent"] = content

        request = urllib.request.Request(
            BREVO_SEND_URL,
            data=json.dumps(payload).encode(),
            headers={"api-key": self.api_key, "accept": "application/json", "content-type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read() or b"{}")
                logger.info("Brevo accepted e-mail %r (messageId %s)", message.subject, body.get("messageId"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise RuntimeError(f"Brevo API error {exc.code}: {detail}") from exc
