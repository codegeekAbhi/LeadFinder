import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from email_finder import search
from evidence import import_csv, record


class ImprovementTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "fixture.db"
        self.profile = "https://www.linkedin.com/in/ana-mora/"
        self.args = dict(path=self.path, dns_check=lambda _: (True, True, "MX"))

    def test_import_feedback_and_employer_change(self):
        csv = f"linkedin_url,company,email,source\n{self.profile},Acme,ana.mora@acme.com,Provider"
        self.assertEqual(import_csv(csv, self.path), (1, []))
        result = search("Ana Mora", self.profile, "Acme", **self.args)
        self.assertEqual(result["status"], "Provider supplied")
        record(self.profile, "Acme", "ana.mora@acme.com", "Bounced", "User feedback", self.path)
        self.assertEqual(import_csv(csv, self.path), (0, []))
        result = search("Ana Mora", self.profile, "Acme", **self.args)
        self.assertTrue(result["cache"])
        self.assertNotIn("ana.mora@acme.com", [x["email"] for x in result["candidates"]])
        result = search("Ana Mora", self.profile, "Other", email_domain="other.com", **self.args)
        self.assertTrue(all(x["email"].endswith("@other.com") for x in result["candidates"]))

    def test_employer_discovery_uses_exact_profile(self):
        indexed = [("Ana Mora - Other | LinkedIn", "https://linkedin.com/in/ana", ""),
                   ("Ana Mora - Acme | LinkedIn", self.profile, "")]
        with patch.dict(os.environ, {"LEADFINDER_SEARCH_URL": "https://search.acme.com"}):
            with patch("email_finder.search_public", return_value=indexed):
                result = search("Ana Mora", self.profile, **self.args)
        self.assertEqual(result["company"], "Acme")
        self.assertEqual(result["sources"], [self.profile])
        self.assertEqual(result["status"], "Not found")
