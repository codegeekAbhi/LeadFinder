import io
from email.message import Message
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_web import handler

class APITests(unittest.TestCase):
    def request(self, origin='http://127.0.0.1:8765', token='test-token', host='127.0.0.1:8765', data=b'{}'):
        cls=handler('test-token',{'http://127.0.0.1:8765'},Path('/tmp/unused-leadfinder-test.db'))
        obj=cls.__new__(cls)
        obj.headers=Message()
        for k,v in {'Origin':origin,'Host':host,'Authorization':'Bearer '+token,'Content-Type':'application/json','Content-Length':str(len(data))}.items(): obj.headers[k]=v
        obj.rfile=io.BytesIO(data)
        obj.path='/api/discover'
        obj.responses=[]
        obj.reply=lambda status,value:obj.responses.append((status,value))
        return obj

    def test_token_origin_and_host_rejected(self):
        for kwargs,status in [({'token':'wrong'},401),({'origin':'https://evil.example'},403),({'host':'evil.example'},403)]:
            obj=self.request(**kwargs)
            obj.do_POST()
            self.assertEqual(obj.responses[-1][0],status)

    def test_request_validation_and_no_smtp(self):
        obj=self.request(data=b'[]');obj.do_POST();self.assertEqual(obj.responses[-1][0],400)
        obj=self.request(data=b'{"name":"Alex Morgan","company":"Acme","domain":"acme.com","linkedin_url":"https://www.linkedin.com/in/alex/"}')
        with patch('local_web.lookup_profile',return_value={'status':'NOT_FOUND','email':None}) as lookup:
            obj.do_POST()
        self.assertEqual(obj.responses[-1][0],200)
        self.assertNotIn('smtp',lookup.call_args.kwargs)
        self.assertEqual(lookup.call_args.kwargs['email_domain'],'acme.com')

    def test_url_is_the_only_required_input(self):
        obj=self.request(data=b'{"linkedin_url":"https://www.linkedin.com/in/alex/"}')
        with patch('local_web.lookup_profile',return_value={'status':'NEEDS_DETAILS','email':None}) as lookup:
            obj.do_POST()
        self.assertEqual(obj.responses[-1][0],200)
        self.assertEqual(lookup.call_args.args,('https://www.linkedin.com/in/alex/',))
        self.assertEqual(lookup.call_args.kwargs['name'],'')
        self.assertEqual(lookup.call_args.kwargs['company'],'')

    def test_inference_flag_requires_boolean(self):
        obj=self.request(data=b'{"linkedin_url":"https://linkedin.com/in/alex/","include_inferred":"yes"}')
        with patch('local_web.lookup_profile') as lookup:
            obj.do_POST()
        self.assertFalse(lookup.called)
        self.assertEqual(obj.responses[-1][0],400)

    def test_health_authenticated(self):
        obj=self.request();obj.path='/api/health';obj.do_GET()
        self.assertEqual(obj.responses[-1][1]['service'],'LeadFinder')

if __name__=='__main__': unittest.main()

