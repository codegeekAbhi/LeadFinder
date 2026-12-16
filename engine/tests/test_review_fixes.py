import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from bs4 import BeautifulSoup
from company_finder import company_key, identity
from email_finder import addresses, search, PUBLIC
from evidence import record, current
from database import connect
from pattern_detector import variants, detect
from smtp_checks import attach, probe
from discover import discover_evidence
from test_smtp_checks import FakeSMTP


class ReviewFixTests(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(variants("Sean O’Neill", "first-last"), ["sean-oneill"])
        self.assertEqual(variants("Ana Maria Mora", "fm.last")[0], "am.mora")
        self.assertEqual(variants("Ana Mora", "first.m.last"), [])
        self.assertEqual(variants("Ana Mora", "f_last"), ["a_mora"])

    def test_identity_fallback_and_conflict(self):
        p = dict(name="Ana Mora", worksFor={"name": "Acme", "url": "https://acme.com"})
        url = "https://www.linkedin.com/in/ana-mora/"
        self.assertEqual(identity([p], "Ana Mora", url)[0], "Acme")
        self.assertEqual(identity([p, p], "Ana Mora", url), ("", "", ""))
        self.assertEqual(identity([dict(p, sameAs="https://linkedin.com/in/another/")], "Ana Mora", url), ("", "", ""))

    def test_long_card_not_multi_person_directory(self):
        soup = BeautifulSoup('<article>Ana Mora ' + 'Biography. '*70 + '<a href="mailto:ana@acme.com">Email</a></article>', 'html.parser')
        self.assertTrue(any(e == 'ana@acme.com' for e, _ in addresses(soup)))
        soup = BeautifulSoup('<div>Ana Mora ana@acme.com Joe Cole joe@acme.com</div>', 'html.parser')
        self.assertEqual(addresses(soup), [])

    def test_company_cache_and_legacy_suppression(self):
        self.assertEqual(company_key('Acme Pvt. Ltd.'), 'acme')
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'test.db'
            kwargs = dict(path=path, dns_check=lambda _: (True, True, 'MX'))
            profile = 'https://www.linkedin.com/in/ana-mora/'
            search('Ana Mora', profile, 'Acme Inc.', email_domain='acme.com', **kwargs)
            self.assertTrue(search('Ana Mora', profile, 'Acme', **kwargs)['cache'])
            record(profile, 'Acme Inc.', 'ana@acme.com', 'Bounced', 'feedback', path)
            with connect(path) as db:
                self.assertEqual(current(db, profile, 'Acme')[0]['status'], 'Bounced')

    def test_rejected_fallback_respects_rate_limit(self):
        original = dict(email='a@acme.com', status='INFERRED', alternatives=[dict(email='ana@acme.com', status='INFERRED')])
        with patch('smtp_checks.check', side_effect=[dict(status='REJECTED', detail='unknown'), dict(status='RATE_LIMITED', detail='Wait one minute')]) as checks:
            result = attach(original)
        self.assertEqual(result['email'], 'ana@acme.com')
        self.assertEqual(result['status'], 'INFERRED')
        self.assertEqual(result['mailbox_verification'], 'RATE_LIMITED')
        self.assertEqual(checks.call_count, 2)
        self.assertEqual(result['alternatives'][0]['smtp']['status'], 'REJECTED')
        self.assertEqual(original['email'], 'a@acme.com')

    def test_transport_failover_and_policy_stop(self):
        targets = [('mx1', '8.8.8.8', 2), ('mx2', '1.1.1.1', 2)]
        good = FakeSMTP([(250, b'ok'), (550, b'5.1.1 unknown')])
        with patch('smtp_checks.destinations', return_value=iter(targets)):
            with patch('smtp_checks.BoundedSMTP'):
                factory = unittest.mock.Mock(side_effect=[TimeoutError(), good])
                result = probe('ana@acme.com', 'me@example.com', factory=factory)
        self.assertEqual(result['status'], 'ACCEPTED')
        self.assertEqual(factory.call_count, 2)
        blocked = FakeSMTP([], mail_code=550)
        with patch('smtp_checks.destinations', return_value=iter(targets)):
            factory = unittest.mock.Mock(return_value=blocked)
            self.assertEqual(probe('ana@acme.com', 'me@example.com', factory=factory)['status'], 'INCONCLUSIVE')
            self.assertEqual(factory.call_count, 1)

    def test_multiple_published_retained(self):
        with TemporaryDirectory() as tmp:
            result = dict(checked='now', domain='acme.com', website='https://acme.com', sources=[], errors=[], routing='MX', status=PUBLIC,
                          candidates=[dict(email=e, status=PUBLIC, source='https://acme.com/team', evidence='named bio') for e in ['ana@acme.com', 'ana.mora@acme.com']])
            with patch('discover.search', return_value=result):
                out = discover_evidence('https://linkedin.com/in/ana-mora', 'Acme', 'Ana Mora', path=Path(tmp)/'db')
            self.assertIsNone(out['email'])
            self.assertTrue(out['review_required'])
            self.assertEqual(len(out['alternatives']), 2)

