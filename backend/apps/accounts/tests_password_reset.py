import re

from django.core import mail
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import PasswordResetCode, Role
from apps.core import factories as f

NEW = "Fresh#Pass2026"


class PasswordResetCodeTests(TestCase):
    def setUp(self):
        self.user = f.user(Role.HOUSEHOLD, email="mukamana@example.org")
        self.client = APIClient()

    def _request(self, email="mukamana@example.org"):
        return self.client.post("/api/auth/password-reset/", {"email": email}, format="json")

    def _code(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def _confirm(self, code, password=NEW, email="mukamana@example.org"):
        return self.client.post("/api/auth/password-reset/confirm/", {"email": email, "code": code, "new_password": password}, format="json")

    def test_code_is_emailed_and_resets_the_password_once(self):
        self.assertEqual(self._request().status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["mukamana@example.org"])
        code = self._code()
        r = self._confirm(code)
        self.assertEqual(r.status_code, 200, r.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW))
        self.assertEqual(self._confirm(code, "Other#Pass2026").status_code, 400)  # single use

    def test_unknown_email_gets_same_answer_and_no_mail(self):
        self.assertEqual(self._request("nobody@example.org").status_code, 200)
        self.assertEqual(mail.outbox, [])

    def test_wrong_code_attempts_are_limited(self):
        self._request()
        code = self._code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(PasswordResetCode.MAX_ATTEMPTS):
            self.assertEqual(self._confirm(wrong).status_code, 400)
        self.assertEqual(self._confirm(code).status_code, 400)  # locked: a new code is needed
        self.user.refresh_from_db()
        self.assertFalse(self.user.check_password(NEW))

    def test_new_request_invalidates_previous_code_and_weak_password_rejected(self):
        self._request()
        first = self._code()
        self._request()
        second = self._code()
        if first != second:
            self.assertEqual(self._confirm(first).status_code, 400)
        r = self._confirm(second, "123")
        self.assertEqual(r.status_code, 400)
        self.assertIn("new_password", r.json())
        self.assertEqual(self._confirm(second).status_code, 200)
