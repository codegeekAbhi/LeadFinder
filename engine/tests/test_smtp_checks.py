from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import smtplib

from smtp_checks import attach, check, destination, probe, reply_kind


class FakeSMTP:
    def __init__(self, responses, mail_code=250):
        self.responses = iter(responses)
        self.mail_code = mail_code
        self.recipients = []
        self.closed = False

    def ehlo(self):
        return 250, b"hello"

    def has_extn(self, name):
        return False

    def mail(self, sender):
        return self.mail_code, b"envelope"

    def rcpt(self, email):
        self.recipients.append(email)
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response

    def rset(self):
        return 250, b"reset"

    def close(self):
        self.closed = True

    def data(self, *args):
        raise AssertionError("Message submission is forbidden")

    def sendmail(self, *args):
        raise AssertionError("Message submission is forbidden")


class SMTPTests(unittest.TestCase):
    def run_probe(self, replies, **kwargs):
        smtp = FakeSMTP(replies, **kwargs)
        result = probe("ana@acme.com", "me@gmail.com",
                       resolve=lambda *_: ("mx.acme.com", "8.8.8.8", 2),
                       factory=lambda *_: smtp)
        self.assertTrue(smtp.closed)
        self.assertLessEqual(len(smtp.recipients), 2)
        return result

    def test_acceptance_requires_rejected_control(self):
        r = self.run_probe([(250, b"ok"), (550, b"5.1.1 no such user")])
        self.assertEqual(r["status"], "ACCEPTED")

    def test_catch_all(self):
        self.assertEqual(self.run_probe([(250, b"ok"), (250, b"ok")])["status"], "CATCH_ALL")

    def test_control_policy_and_temporary_are_inconclusive(self):
        for code, text in [(550, b"5.7.1 blocked"), (451, b"try later"), (252, b"cannot verify")]:
            self.assertEqual(self.run_probe([(250, b"ok"), (code, text)])["status"], "INCONCLUSIVE")
            self.assertEqual(reply_kind(code, text), "INCONCLUSIVE")

    def test_rejection_and_unavailable(self):
        self.assertEqual(self.run_probe([(550, b"5.1.1 user unknown")])["status"], "REJECTED")
        self.assertEqual(self.run_probe([TimeoutError()])["status"], "INCONCLUSIVE")
        self.assertEqual(self.run_probe([], mail_code=550)["status"], "INCONCLUSIVE")

    def test_cache_and_shared_domain_limits(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "smtp.db"
            with patch("smtp_checks.probe", return_value={"status": "ACCEPTED", "detail": "ok", "checked": "now", "log": []}) as run:
                self.assertEqual(check("ana@acme.com", "me@gmail.com", path)["status"], "ACCEPTED")
                self.assertTrue(check("ana@acme.com", "me@gmail.com", path)["cache_hit"])
                self.assertEqual(check("joe@acme.com", "me@gmail.com", path)["status"], "RATE_LIMITED")
                self.assertEqual(run.call_count, 1)

    def test_disabled_and_inference_stays_inferred(self):
        self.assertEqual(check("ana@acme.com")["status"], "DISABLED")
        candidate = dict(email="ana@acme.com", status="INFERRED", alternatives=[])
        with patch("smtp_checks.check", return_value={"status": "ACCEPTED", "detail": "ok"}):
            self.assertEqual(attach(candidate)["status"], "INFERRED")
        with patch("smtp_checks.check", return_value={"status": "REJECTED", "detail": "unknown"}):
            result = attach(candidate)
            self.assertEqual(result["status"], "INVALID")
            self.assertIsNone(result["email"])

    def test_private_mx_is_rejected_before_connection(self):
        class Row:
            preference = 0
            exchange = "mx.acme.com."
            def __str__(self):
                return "127.0.0.1"
        resolver = unittest.mock.Mock()
        resolver.resolve.return_value = [Row()]
        with patch("smtp_checks.dns.resolver.Resolver", return_value=resolver):
            with self.assertRaisesRegex(ValueError, "non-public"):
                destination("acme.com", __import__("time").monotonic()+15)
