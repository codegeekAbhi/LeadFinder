import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class MCPProtocolTests(unittest.TestCase):
    def test_handshake_tools_and_explicit_feedback_round_trip(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            env = dict(os.environ, LEADFINDER_DB=str(Path(tmp) / 'test.db'), LEADFINDER_SEARCH_URL='')
            requests = [
                dict(jsonrpc='2.0', id=1, method='initialize', params={'protocolVersion': '2025-03-26'}),
                dict(jsonrpc='2.0', id=2, method='tools/list'),
                dict(jsonrpc='2.0', id=3, method='tools/call', params={'name': 'record_work_email', 'arguments': {
                    'linkedin_url': 'https://www.linkedin.com/in/fictional-alex-morgan/',
                    'full_name': 'Alex Morgan', 'company': 'Acme', 'email': 'alex@acme.com',
                    'status': 'Previously confirmed', 'source': 'Fictional protocol test'}}),
                dict(jsonrpc='2.0', id=4, method='tools/call', params={'name': 'find_work_emails', 'arguments': {
                    'contacts': [{'linkedin_url': 'https://www.linkedin.com/in/unknown-fixture/'}]}})
            ]
            process = subprocess.run([sys.executable, '-B', str(root / 'scripts/server.py')],
                                     input=''.join(json.dumps(r) + '\n' for r in requests),
                                     capture_output=True, text=True, env=env, timeout=20)
            self.assertEqual(process.returncode, 0, process.stderr)
            replies = [json.loads(line) for line in process.stdout.splitlines()]
            self.assertEqual(len(replies), 4)
            self.assertEqual(replies[0]['result']['serverInfo']['version'], '2.2.1')
            self.assertEqual({tool['name'] for tool in replies[1]['result']['tools']},
                             {'find_work_emails', 'record_work_email', 'check_work_email'})
            self.assertEqual(json.loads(replies[2]['result']['content'][0]['text'])['status'], 'SAVED')
            result = json.loads(replies[3]['result']['content'][0]['text'])[0]
            self.assertEqual(result['status'], 'NEEDS_DETAILS')
            self.assertIsNone(result['email'])
