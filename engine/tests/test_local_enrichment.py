import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from batch import enrich_batch, enrich_one
from database import connect
from discover import discover
from evidence import import_csv, record
from matching import match


class LocalEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "lookup.db"
        self.profile = "https://www.linkedin.com/in/ana-mora/"
        self.csv = ("linkedin_url,company,email,full_name\n" +
                    self.profile + ",Acme,ana.mora@acme.com,Ana Mora\n")
        import_csv(self.csv, self.path)
        self.opts = dict(path=self.path, dns_check=lambda _: (True, True, "MX records found"))

    def test_exact_identifiers_and_no_email_fallback(self):
        self.assertEqual(match(email="wrong@acme.com", name="Ana Mora",
                               company="Acme", path=self.path)["status"], "UNMATCHED")
        self.assertEqual(match(profile="linkedin.com/in/ana-mora/?trk=abc",
                               company="Acme, Inc.", path=self.path)["status"], "MATCHED")
        self.assertEqual(match(name="Ana Mora", company="Acme", path=self.path)["status"], "MATCHED")

    def test_provider_data_is_not_verified(self):
        result = enrich_one(dict(email="ana.mora@acme.com", company="Acme"), **self.opts)
        self.assertNotIn(result["status"], {"VERIFIED", "PUBLICLY_DOCUMENTED"})
        self.assertEqual(result["match"]["status"], "MATCHED")

    def test_imported_pattern_reused(self):
        result = discover("https://linkedin.com/in/joe-cole/", "Acme", "Joe Cole",
                          email_domain="acme.com", **self.opts)
        self.assertEqual(result["status"], "INFERRED")
        self.assertEqual(result["email"], "joe.cole@acme.com")

    def test_confirmation_expiry_and_invalid_routing(self):
        record(self.profile, "Acme", "ana.mora@acme.com", "Previously confirmed", "Direct reply", self.path)
        self.assertEqual(discover(self.profile, "Acme", **self.opts)["status"], "VERIFIED")
        bad = discover(self.profile, "Acme", path=self.path,
                       dns_check=lambda _: (True, False, "Null MX"))
        self.assertEqual(bad["status"], "INVALID")
        self.assertIsNone(bad["email"])
        with connect(self.path) as db:
            db.execute("UPDATE address_evidence SET created_at='2020-01-01'")
        result = discover(self.profile, "Acme", "Ana Mora", **self.opts)
        self.assertNotEqual(result["status"], "VERIFIED")

    def test_batch_duplicates_preserve_rows(self):
        rows = [dict(linkedin_url=self.profile, company="Acme", name="Ana Mora")] * 2
        with patch("batch.discover", return_value={"status": "NOT_FOUND"}) as lookup:
            results = enrich_batch(rows, path=self.path)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[1]["duplicate_of"], 1)
        self.assertEqual(lookup.call_count, 1)

    def test_miss_cache_invalidates_on_evidence(self):
        row = dict(linkedin_url=self.profile, company="Acme", name="Ana Mora")
        with patch("batch.discover", return_value={"status": "NOT_FOUND"} ) as lookup:
            enrich_one(row, path=self.path)
            enrich_one(row, path=self.path)
            self.assertEqual(lookup.call_count, 1)
            record(self.profile, "Acme", "ana.mora@acme.com", "Previously confirmed", "User", self.path)
            enrich_one(row, path=self.path)
            self.assertEqual(lookup.call_count, 2)
