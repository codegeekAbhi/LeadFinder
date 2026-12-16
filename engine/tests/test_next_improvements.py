import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup

from company_finder import text_context, official_site_candidates
from email_finder import search, STRONG, WEAK, GUESS
from pattern_detector import variants
from smtp_checks import attach
from discover import discover


class Provider:
    def __init__(self, pages):
        self.pages, self.calls = pages, []
    def fetch(self, url):
        self.calls.append(url)
        return url, self.pages[url]


class NextImprovementTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'fixture.db'
        self.profile = 'https://www.linkedin.com/in/ana-mora/'
        self.kw = dict(path=self.path, dns_check=lambda _: (True, True, 'MX'))

    def test_middle_is_not_standalone_surname(self):
        self.assertEqual(variants('Ana Maria Mora', 'first.last'), ['ana.mora', 'ana.mariamora', 'ana.maria-mora'])
        self.assertEqual(variants('Ana Maria Mora', 'first.m.last'), ['ana.m.mora'])

    def test_explicit_employer_overrides_conflicting_jsonld(self):
        source = 'https://old.example/bio'
        html = '<script type="application/ld+json">' + json.dumps(dict(
            **{'@type': 'Person'}, name='Ana Mora', sameAs=self.profile,
            worksFor={'name':'Old Employer', 'url':'https://old.example'}, jobTitle='Old role')) + '</script>'
        result = search('Ana Mora', self.profile, 'New Employer', email_domain='new.example',
                        sources=[source], provider=Provider({source:html}), **self.kw)
        self.assertEqual(result['domain'], 'new.example')
        self.assertTrue(result['candidates'])
        self.assertEqual(result['title'], '')
        self.assertTrue(any('Employer conflict' in e for e in result['errors']))
        self.assertTrue(all(c['email'].endswith('@new.example') for c in result['candidates']))

    def test_changed_employer_does_not_fetch_old_research(self):
        source = 'https://old.example/bio'
        search('Ana Mora', self.profile, 'Old Employer', email_domain='old.example', sources=[source],
               provider=Provider({source:'<title>Old Employer</title>'}), **self.kw)
        provider = Provider({})
        result = search('Ana Mora', self.profile, 'New Employer', email_domain='new.example', provider=provider, **self.kw)
        self.assertEqual(provider.calls, [])
        self.assertEqual(result['research_urls'], [])
        self.assertEqual(result['company'], 'New Employer')

    def test_meta_context_is_not_identity_confirmation(self):
        soup = BeautifulSoup('<meta name="description" content="Ana Mora leads product at Acme">', 'html.parser')
        self.assertTrue(text_context(soup, 'Ana Mora', 'Acme Inc.'))
        self.assertFalse(text_context(soup, 'Ann Mora', 'Acme'))
        self.assertFalse(text_context(soup, 'Ana Mora', 'Old Employer'))

    def test_domain_search_requires_page_validation(self):
        site = 'https://acme.example'
        provider = Provider({site:'<title>Acme | Official website</title>'})
        with patch.dict(os.environ, {'LEADFINDER_SEARCH_URL':'https://search.example'}), patch(
                'email_finder.search_public', side_effect=[[], [('Acme | Official website', site, '')]]):
            result = search('Ana Mora', self.profile, 'Acme', provider=provider, **self.kw)
        self.assertEqual(result['domain'], 'acme.example')
        self.assertIn(site, result['sources'])
        self.assertEqual(result['status'], GUESS)

    def test_ambiguous_domain_search_stays_unresolved(self):
        sites = ['https://acme.example', 'https://acme.other']
        provider = Provider({s:'<title>Acme | Home</title>' for s in sites})
        with patch.dict(os.environ, {'LEADFINDER_SEARCH_URL':'https://search.example'}), patch(
                'email_finder.search_public', side_effect=[[], [('Acme', s, '') for s in sites]]):
            result = search('Ana Mora', self.profile, 'Acme', provider=provider, **self.kw)
        self.assertEqual(result['domain'], '')
        self.assertEqual(result['candidates'], [])
        self.assertEqual(official_site_candidates([('Acme', 'https://directory.example/acme', '')], 'Acme'), [])

    def test_weak_patterns_share_slots_and_no_guesses(self):
        examples = [('Joe Cole','joe.cole@acme.example','https://acme.example/joe'),
                    ('Jill Fox','jfox@acme.example','https://acme.example/jill')]
        result = search('Ana Maria Mora', self.profile, 'Acme', email_domain='acme.example', manual=examples, **self.kw)
        self.assertEqual([c['email'] for c in result['candidates'][:2]], ['ana.mora@acme.example','amora@acme.example'])
        self.assertTrue(all(c['status']==WEAK for c in result['candidates']))

    def test_risk_preserves_identity_and_selects_stronger_source(self):
        for status, risk in [('CATCH_ALL','catch_all'), ('INCONCLUSIVE','inconclusive'), ('ACCEPTED','accepted')]:
            row = dict(email='ana@acme.example', status='INFERRED', alternatives=[])
            with patch('smtp_checks.check', return_value=dict(status=status, detail='test')):
                result = attach(row)
            self.assertEqual(result['status'], 'INFERRED')
            self.assertEqual(result['delivery_risk'], risk)
            self.assertEqual(result['risky'], status!='ACCEPTED')
        row = dict(email='ana@acme.example', status='INFERRED', alternatives=[dict(email='ana.mora@acme.example',status='PUBLICLY_DOCUMENTED')])
        with patch('smtp_checks.check', return_value=dict(status='CATCH_ALL',detail='test')):
            result = attach(row)
        self.assertEqual(result['email'], 'ana.mora@acme.example')
        self.assertEqual(result['delivery_risk'], 'not_checked')
        self.assertEqual(result['alternatives'][0]['delivery_risk'], 'catch_all')
        self.assertTrue(result['review_required'])
        self.assertNotIn('smtp', result)

