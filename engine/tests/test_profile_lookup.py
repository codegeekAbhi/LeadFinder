import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from database import connect
from evidence import record, import_csv
from profile_lookup import lookup_profile, indexed_context, structured_context, evidence_only

PROFILE='https://www.linkedin.com/in/alex-morgan/'

class ProfileLookupTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'fixture.db'
        self.kw=dict(path=self.path,endpoint='')

    def test_no_name_from_slug_and_no_guesses_without_evidence(self):
        result=lookup_profile(PROFILE,**self.kw)
        self.assertIsNone(result['email'])
        self.assertEqual(result['status'],'NEEDS_DETAILS')
        self.assertEqual(result['name'],'')
        self.assertEqual(result['missing_fields'],['name','company'])

    def test_exact_profile_index_resolution(self):
        rows=[('Alex Morgan - Product Manager at Acme | LinkedIn',PROFILE,'')]
        context=indexed_context(rows,PROFILE)
        self.assertEqual((context[0]['name'],context[0]['company']),('Alex Morgan','Acme'))
        self.assertEqual(indexed_context([('Wrong Person - CEO at Other | LinkedIn','https://linkedin.com/in/other/','')],PROFILE),[])
        self.assertEqual(indexed_context([('Alex Morgan - Former CEO at Old | LinkedIn',PROFILE,'')],PROFILE),[])

    def test_public_search_passes_resolved_context_to_discovery(self):
        rows=[('Alex Morgan - Product Manager at Acme | LinkedIn',PROFILE,'')]
        found=dict(profile=PROFILE,name='Alex Morgan',company='Acme',domain='acme.com',email='alex@acme.com',status='PUBLICLY_DOCUMENTED',
                   source='https://acme.com/team/alex',evidence='Named public bio',alternatives=[],errors=[])
        with patch('profile_lookup.discover',return_value=found) as discover:
            result=lookup_profile(PROFILE,path=self.path,endpoint='https://search.example',search_fn=lambda *_:rows)
        self.assertEqual(discover.call_args.args,(PROFILE,'Acme','Alex Morgan'))
        self.assertEqual(result['email'],'alex@acme.com')
        self.assertEqual(result['status'],'PUBLICLY_DOCUMENTED')

    def test_conflicting_indexed_employers_need_input(self):
        rows=[('Alex Morgan - CEO at Acme | LinkedIn',PROFILE,''),('Alex Morgan - CEO at Other | LinkedIn',PROFILE,'')]
        with patch('profile_lookup.discover') as discover:
            result=lookup_profile(PROFILE,path=self.path,endpoint='https://search.example',search_fn=lambda *_:rows)
        self.assertFalse(discover.called)
        self.assertEqual(result['missing_fields'],['company'])
        self.assertIsNone(result['email'])

    def test_exact_profile_required_for_structured_context(self):
        p={'name':'Alex Morgan','worksFor':{'name':'Acme','url':'https://acme.com'},'sameAs':PROFILE}
        self.assertEqual(list(structured_context([p],PROFILE,'https://acme.com/team'))[0]['company'],'Acme')
        p['sameAs']='https://linkedin.com/in/other/'
        self.assertEqual(list(structured_context([p],PROFILE,'https://acme.com/team')),[])

    def test_local_confirmed_email_can_be_found_with_url_only(self):
        import_csv(f'linkedin_url,company,email,full_name\n{PROFILE},Acme,alex@acme.com,Alex Morgan',self.path)
        record(PROFILE,'Acme','alex@acme.com','Previously confirmed','Direct reply',self.path)
        result=lookup_profile(PROFILE,**self.kw,dns_check=lambda _:(True,True,'MX'))
        self.assertEqual(result['email'],'alex@acme.com')
        self.assertEqual(result['status'],'VERIFIED')

    def test_provider_email_not_promoted_to_supported(self):
        import_csv(f'linkedin_url,company,email,full_name\n{PROFILE},Acme,alex@acme.com,Alex Morgan',self.path)
        with patch('profile_lookup.discover',return_value=dict(profile=PROFILE,name='Alex Morgan',company='Acme',domain='acme.com',status='NOT_FOUND',email=None,
                alternatives=[dict(email='alex@acme.com',status='NOT_FOUND',method='Provider supplied')],errors=[])):
            result=lookup_profile(PROFILE,**self.kw)
        self.assertIsNone(result['email'])
        self.assertEqual(result['withheld_candidates'],1)
        self.assertEqual(result['alternatives'],[])

    def test_inference_and_smtp_acceptance_never_become_found(self):
        for status in ['INFERRED','NOT_FOUND','UNVERIFIED_GUESS']:
            result=evidence_only(dict(email='alex@acme.com',status=status,source='',evidence='first',smtp={'status':'ACCEPTED'},alternatives=[]))
            self.assertIsNone(result['email'])
            self.assertEqual(result['status'],'NOT_FOUND')
            self.assertEqual(result['alternatives'],[])

    def test_multiple_documented_addresses_and_missing_source_need_review(self):
        result=evidence_only(dict(email='alex@acme.com',status='PUBLICLY_DOCUMENTED',source='https://acme.com/team',alternatives=[
            dict(email='alex.morgan@acme.com',status='PUBLICLY_DOCUMENTED',source='https://acme.com/bio')]))
        self.assertIsNone(result['email']);self.assertEqual(result['status'],'NEEDS_REVIEW')
        result=evidence_only(dict(email='alex@acme.com',status='PUBLICLY_DOCUMENTED',source='',alternatives=[]))
        self.assertIsNone(result['email'])

    def test_only_website_needed_after_identity_resolution(self):
        with patch('profile_lookup.discover',return_value=dict(profile=PROFILE,name='Alex Morgan',company='Acme',domain='',email=None,status='NOT_FOUND',errors=[])):
            result=lookup_profile(PROFILE,name='Alex Morgan',company='Acme',**self.kw)
        self.assertEqual(result['missing_fields'],['website'])

    def test_stale_import_does_not_resolve_profile(self):
        import_csv(f'linkedin_url,company,email,full_name\n{PROFILE},Acme,alex@acme.com,Alex Morgan',self.path)
        with connect(self.path) as db:
            db.execute("UPDATE address_evidence SET created_at=datetime('now','-365 days')")
        result=lookup_profile(PROFILE,**self.kw)
        self.assertEqual(result['status'],'NEEDS_DETAILS')
        self.assertEqual(result['name'],'')

    def test_explicit_company_ignores_conflicting_old_context(self):
        import_csv(f'linkedin_url,company,email,full_name\n{PROFILE},Old,alex@old.com,Alex Morgan',self.path)
        with patch('profile_lookup.discover',return_value=dict(profile=PROFILE,name='Alex Morgan',company='New',domain='new.com',email=None,status='INFERRED',errors=[])) as discover:
            result=lookup_profile(PROFILE,name='Alex Morgan',company='New',email_domain='new.com',**self.kw)
        self.assertEqual(discover.call_args.args,(PROFILE,'New','Alex Morgan'))
        self.assertIsNone(result['email'])

if __name__=='__main__':unittest.main()
