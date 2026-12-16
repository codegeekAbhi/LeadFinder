import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup

from database import connect
from discover import discover_evidence
from email_finder import search, addresses, WEAK, PUBLIC, PIPELINE_VERSION
from company_finder import official_site_candidates, site_matches_company
from profile_lookup import evidence_only, indexed_context, lookup_profile
from pattern_detector import variants
from smtp_checks import attach
from version import VERSION

PROFILE='https://www.linkedin.com/in/ana-mora/'

class Provider:
    def __init__(self,pages):self.pages=pages;self.calls=[]
    def fetch(self,url):
        self.calls.append(url)
        if url not in self.pages:raise OSError('Offline fixture')
        return url,self.pages[url]

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'fixture.db'
        self.kw=dict(path=self.path,dns_check=lambda _:(True,True,'Mock MX'))

    def test_domain_match_resolves_only_a_unique_published_winner(self):
        base=dict(email='ana@old.com',status='PUBLICLY_DOCUMENTED',source='https://acme.com/bio',domain='acme.com',alternatives=[
            dict(email='ana@acme.com',status='PUBLICLY_DOCUMENTED',source='https://acme.com/bio')])
        result=evidence_only(base)
        self.assertEqual(result['email'],'ana@acme.com')
        self.assertEqual(result['alternatives'][0]['email'],'ana@old.com')
        base['alternatives'].append(dict(email='ana.mora@acme.com',status='PUBLICLY_DOCUMENTED',source='https://acme.com/bio'))
        self.assertEqual(evidence_only(base)['status'],'NEEDS_REVIEW')

    def test_inference_is_explicit_and_never_includes_bare_guesses(self):
        row=dict(email='ana.mora@acme.com',status='INFERRED',domain='acme.com',evidence='Observed first.last',alternatives=[])
        self.assertIsNone(evidence_only(row)['email'])
        result=evidence_only(row,include_inferred=True)
        self.assertEqual(result['status'],'INFERRED')
        self.assertTrue(result['risky'])
        self.assertFalse(result['identity_review_required'])
        row['status']='NOT_FOUND'
        self.assertIsNone(evidence_only(row,include_inferred=True)['email'])
        row['status']='INFERRED';row['smtp']={'status':'REJECTED'}
        self.assertIsNone(evidence_only(row,include_inferred=True)['email'])

    def test_alias_pattern_cache_and_save_share_company(self):
        search('Ana Mora',PROFILE,'Acme Inc.',email_domain='acme.com',
               manual=[('Joe Cole','joe.cole@acme.com','https://acme.com/joe')],**self.kw)
        result=search('Beth Fox','https://linkedin.com/in/beth-fox/','Acme',email_domain='acme.com',
                      refresh=True,provider=Provider({}),**self.kw)
        self.assertEqual(result['status'],WEAK)
        with connect(self.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM companies').fetchone()[0],1)

    def test_stale_unknown_employer_does_not_reuse_old_sources(self):
        source='https://acme.com/bio'
        search('Ana Mora',PROFILE,'Acme',email_domain='acme.com',sources=[source],provider=Provider({source:'<p>Old page</p>'}),**self.kw)
        with connect(self.path) as db:db.execute("UPDATE contacts SET updated_at=datetime('now','-365 days')")
        provider=Provider({})
        result=search('Ana Mora',PROFILE,provider=provider,**self.kw)
        self.assertEqual(result['company'],'')
        self.assertEqual(provider.calls,[])

    def test_locale_and_meta_site_evidence(self):
        rows=[('Acme | Home','https://acme.com/en/',''),('Directory','https://other.com/acme','official website of Acme')]
        self.assertEqual(official_site_candidates(rows,'Acme'),['https://acme.com/en/'])
        page=BeautifulSoup('<title>Products</title><meta property="og:site_name" content="Acme">','html.parser')
        self.assertTrue(site_matches_company(page,'Acme Inc.'))
        unrelated=BeautifulSoup('<title>Company directory</title><meta name="description" content="Acme is listed here">','html.parser')
        self.assertFalse(site_matches_company(unrelated,'Acme'))

    def test_headline_segments_and_sibling_heading_mail_link(self):
        rows=[('Ana Mora | Corporate Vice President | Acme | LinkedIn',PROFILE,'')]
        self.assertEqual(indexed_context(rows,PROFILE)[0]['company'],'Acme')
        soup=BeautifulSoup('<h2>Ana Mora</h2><span><a href="mailto:ana.mora@acme.com?subject=Hello">Email</a></span>','html.parser')
        self.assertIn(('ana.mora@acme.com','Ana Mora Email'),addresses(soup))

    def test_hyphenated_names_and_initials(self):
        self.assertIn('ana.smith-jones',variants('Ana Smith-Jones','first.last'))
        self.assertIn('ana.smithjones',variants('Ana Smith-Jones','first.last'))
        self.assertIn('ana.de-la-cruz',variants('Ana de la Cruz','first.last'))
        self.assertNotIn('ana.maria',variants('Ana Maria Mora','first.last'))
        self.assertEqual(variants('Ana Mora','f.l'),['a.m'])

    def test_explicit_employer_and_domain_do_not_erase_public_address(self):
        url='https://acme.com/bio'
        person={'@type':'Person','name':'Ana Mora','sameAs':PROFILE,'worksFor':{'name':'Old Co','url':'https://old.com'}}
        html='<script type="application/ld+json">'+json.dumps(person)+'</script><p>Ana Mora <a href="mailto:ana.mora@acme.com">Email</a></p>'
        result=lookup_profile(PROFILE,name='Ana Mora',company='Acme',email_domain='acme.com',
                              sources=[url],provider=Provider({url:html}),endpoint='',**self.kw)
        self.assertEqual(result['email'],'ana.mora@acme.com')
        self.assertEqual(result['status'],'PUBLICLY_DOCUMENTED')
        self.assertTrue(result['employer_conflict'])
        self.assertTrue(result['warnings'])

    def test_fallback_check_is_bounded_and_preserves_inference(self):
        row=dict(email='ana@acme.com',status='INFERRED',alternatives=[dict(email='ana.mora@acme.com',status='INFERRED')])
        with patch('smtp_checks.check',side_effect=[dict(status='REJECTED',detail='Unknown'),dict(status='ACCEPTED',detail='Accepted')]) as check:
            result=attach(row)
        self.assertEqual(check.call_count,2)
        self.assertEqual(result['email'],'ana.mora@acme.com')
        self.assertEqual(result['status'],'INFERRED')
        self.assertEqual(result['mailbox_verification'],'ACCEPTED')
        self.assertEqual(result['alternatives'][0]['smtp']['status'],'REJECTED')

    def test_runtime_versions_match_manifests(self):
        root=Path(__file__).resolve().parents[2]
        self.assertEqual(PIPELINE_VERSION,VERSION)
        for name in ['plugin.json','.codex-plugin/plugin.json']:
            self.assertEqual(json.loads((root/name).read_text())['version'],VERSION)
