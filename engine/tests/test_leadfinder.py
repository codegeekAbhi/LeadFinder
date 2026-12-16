from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace

import dns.resolver
from bs4 import BeautifulSoup

from company_finder import domain, linkedin
from database import connect
from email_finder import addresses, GUESS, MISSING, PUBLIC, STRONG, WEAK, pattern_status, search
from mail_checks import routing
from pattern_detector import detect, variants
from search_providers import public_url, request
from unittest.mock import patch


class Provider:
    def __init__(self, html):
        self.html = html
        self.calls = 0

    def fetch(self, url):
        self.calls += 1
        if self.html is None:
            raise OSError("offline")
        return url, self.html


class LookupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "fixture.db"
        self.profile = "https://www.linkedin.com/in/ana-mora/"
        self.params = dict(path=self.path, dns_check=lambda _: (True, True, "MX"))

    def test_normalization(self):
        self.assertEqual(variants("Dr. Ána María de la-Cruz", "flast"),
                         ["alacruz", "amariadelacruz"])
        self.assertEqual(variants("Sean O’Neill", "first.last"), ["sean.oneill"])

    def test_domain_and_profile(self):
        self.assertEqual(domain("https://www.acme.com/about"), "acme.com")
        self.assertEqual(linkedin(self.profile + "?a=b"), self.profile)
        for bad in ("http://linkedin.com/in/ana/", "https://linkedin.com/company/acme/"):
            with self.assertRaises(ValueError):
                linkedin(bad)

    def test_extraction(self):
        self.assertIn(("ana.mora@acme.com", "Ana Mora Email"), addresses(
            BeautifulSoup('<p>Ana Mora <a href="mailto:ana.mora@acme.com">Email</a></p>', "html.parser")))

    def test_pattern_strength_and_candidates(self):
        examples = [("Joe Cole", "joe.cole@acme.com", "https://acme.com/joe"),
                    ("Jill Fox", "jill.fox@acme.com", "https://acme.com/jill")]
        self.assertEqual(detect(examples, "acme.com")[0][0], "first.last")
        self.assertEqual(pattern_status(examples), STRONG)
        self.assertEqual(pattern_status(examples[:1]), WEAK)
        self.assertEqual(pattern_status([]), GUESS)
        r = search("Ana Mora", self.profile, "Acme", email_domain="acme.com",
                   manual=examples, **self.params)
        self.assertEqual(r["candidates"][0]["email"], "ana.mora@acme.com")

    def test_identity_exact_and_cache(self):
        provider = Provider('''<script type="application/ld+json">
          {"@type":"Person","name":"Ana Mora","sameAs":"https://linkedin.com/in/ana-mora",
           "jobTitle":"Engineer","worksFor":{"name":"Acme","url":"https://acme.com"},
           "email":"ana.mora@acme.com"}</script>''')
        r = search("Ana Mora", self.profile, sources=["https://acme.com/bio"], provider=provider,
                   **self.params)
        self.assertEqual((r["status"], r["company"], r["title"]), (PUBLIC, "Acme", "Engineer"))
        self.assertTrue(search("Ana Mora", self.profile, provider=provider, **self.params)["cache"])
        self.assertEqual(provider.calls, 1)
        search("Ana Mora", self.profile, provider=provider, refresh=True, **self.params)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM contacts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM search_history WHERE cache_hit").fetchone()[0], 1)

    def test_missing_and_unavailable(self):
        provider = Provider(None)
        r = search("Ana Mora", self.profile, sources=["https://acme.com"], provider=provider, **self.params)
        self.assertEqual(r["status"], MISSING)
        self.assertTrue(r["errors"])
        self.assertIn("company name", r["message"])

    def test_routing(self):
        class Resolver:
            def resolve(self, name, kind):
                if name == "missing.com":
                    raise dns.resolver.NXDOMAIN
                return [SimpleNamespace(exchange="." if name == "null.com" else "mx.acme.com.")]
        self.assertEqual(routing("null.com", Resolver())[:2], (True, False))
        self.assertEqual(routing("acme.com", Resolver())[:2], (True, True))
        self.assertEqual(routing("missing.com", Resolver())[:2], (False, False))

    def test_private_destination_and_restricted_profile(self):
        with self.assertRaises(ValueError):
            public_url(self.profile)
        with patch("search_providers.socket.getaddrinfo",
                   return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaisesRegex(ValueError, "non-public"):
                request("https://acme.com")


if __name__ == "__main__":
    unittest.main()
