import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from internal_pipeline import find_contacts, record_contact

PROFILE = 'https://www.linkedin.com/in/fictional-alex-morgan/'


class InternalPipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'fixture.db'
        class OfflineProvider:
            def fetch(self, url):
                raise OSError('Offline test fixture')
        self.options = dict(path=self.path, endpoint='', provider=OfflineProvider(), dns_check=lambda _: (True, True, 'Mock MX'))

    def feedback(self, status='Previously confirmed'):
        return dict(linkedin_url=PROFILE, full_name='Alex Morgan', company='Acme',
                    email='alex@acme.com', status=status, source='Explicit fictional user correction')

    def test_url_only_miss_requests_missing_context(self):
        result = find_contacts([dict(linkedin_url=PROFILE)], **self.options)[0]
        self.assertEqual(result['status'], 'NEEDS_DETAILS')
        self.assertIsNone(result['email'])

    def test_saved_confirmation_is_found_by_exact_profile(self):
        saved = record_contact(self.feedback(), self.path)
        self.assertEqual(saved['status'], 'SAVED')
        result = find_contacts([dict(linkedin_url=PROFILE)], **self.options)[0]
        self.assertEqual(result['email'], 'alex@acme.com')
        self.assertEqual(result['status'], 'VERIFIED')

    def test_provider_data_is_not_confirmation(self):
        record_contact(self.feedback('Provider supplied'), self.path)
        result = find_contacts([dict(linkedin_url=PROFILE)], **self.options)[0]
        self.assertIsNone(result['email'])
        self.assertEqual(result['status'], 'NOT_FOUND')

    def test_wrong_identifier_never_falls_back(self):
        record_contact(self.feedback(), self.path)
        result = find_contacts([dict(email='wrong@acme.com', full_name='Alex Morgan', company='Acme')], **self.options)[0]
        self.assertIsNone(result['email'])
        self.assertEqual(result['status'], 'NOT_FOUND')

    def test_feedback_suppresses_confirmed_address(self):
        record_contact(self.feedback(), self.path)
        record_contact(self.feedback('Bounced'), self.path)
        result = find_contacts([dict(linkedin_url=PROFILE, full_name='Alex Morgan', company='Acme', website='https://acme.com')], **self.options)[0]
        self.assertIsNone(result['email'])

    def test_limits_and_invalid_rows(self):
        with self.assertRaises(ValueError):
            find_contacts([{}] * 41, **self.options)
        result = find_contacts([dict(linkedin_url=123)], **self.options)[0]
        self.assertEqual(result['status'], 'ERROR')
