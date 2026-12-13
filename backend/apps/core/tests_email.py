import json
from unittest import mock

from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings

from apps.core.email_backends import BrevoEmailBackend


class _Response:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@override_settings(BREVO_API_KEY="test-key", DEFAULT_FROM_EMAIL="ECOSMART RWANDA <sender@example.com>")
class BrevoBackendTests(SimpleTestCase):
    def test_posts_text_and_html_to_brevo(self):
        msg = EmailMultiAlternatives("Reset code", "Code: 123456", None, ["user@example.com"])
        msg.attach_alternative("<p>Code: 123456</p>", "text/html")
        with mock.patch("urllib.request.urlopen", return_value=_Response(b'{"messageId": "<m1>"}')) as urlopen:
            sent = BrevoEmailBackend().send_messages([msg])
        self.assertEqual(sent, 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(request.get_header("Api-key"), "test-key")
        payload = json.loads(request.data)
        self.assertEqual(payload["sender"], {"email": "sender@example.com", "name": "ECOSMART RWANDA"})
        self.assertEqual(payload["to"], [{"email": "user@example.com"}])
        self.assertEqual(payload["textContent"], "Code: 123456")
        self.assertEqual(payload["htmlContent"], "<p>Code: 123456</p>")

    def test_api_error_raises_unless_fail_silently(self):
        import urllib.error

        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
        error.read = lambda: b'{"code":"unauthorized"}'
        msg = EmailMultiAlternatives("s", "b", None, ["user@example.com"])
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError):
                BrevoEmailBackend().send_messages([msg])
            self.assertEqual(BrevoEmailBackend(fail_silently=True).send_messages([msg]), 0)
