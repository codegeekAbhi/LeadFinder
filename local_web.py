"""Serve the Pages interface and an authenticated loopback-only research API."""
import argparse
import hmac
from http.server import SimpleHTTPRequestHandler, HTTPServer
import json
import os
import webbrowser
from pathlib import Path
import secrets
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'engine'))
from profile_lookup import lookup_profile
from company_finder import domain
from version import VERSION


def handler(token, allowed_origins, db_path):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT / 'docs'), **kwargs)

        def log_message(self, *_):
            pass  # Do not write contacts, request URLs, or tokens to logs.

        def end_headers(self):
            origin = self.headers.get('Origin', '')
            if origin in allowed_origins:
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            super().end_headers()

        def reply(self, status, value):
            payload = json.dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def host_ok(self):
            return self.headers.get('Host', '') in {urlsplit(o).netloc for o in allowed_origins
                                                   if urlsplit(o).hostname in {'localhost', '127.0.0.1'}}

        def authorized(self):
            origin = self.headers.get('Origin')
            if not self.host_ok() or (origin and origin not in allowed_origins):
                self.reply(403, {'error': 'Host or origin is not allowed'})
                return False
            supplied = self.headers.get('Authorization', '')
            if not hmac.compare_digest(supplied.encode(), ('Bearer ' + token).encode()):
                self.reply(401, {'error': 'A valid access token is required'})
                return False
            return True

        def do_OPTIONS(self):
            if not self.host_ok() or self.headers.get('Origin') not in allowed_origins:
                return self.reply(403, {'error': 'Origin is not allowed'})
            self.send_response(204)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
            self.end_headers()

        def do_GET(self):
            if not self.host_ok():
                return self.reply(403, {'error': 'Host is not allowed'})
            if self.path == '/api/health':
                if self.authorized():
                    self.reply(200, {'service': 'LeadFinder', 'version': VERSION, 'profile_lookup': True, 'search_configured': bool(os.getenv('LEADFINDER_SEARCH_URL'))})
            elif self.path.startswith('/api/'):
                self.reply(404, {'error': 'Not found'})
            else:
                super().do_GET()

        def do_POST(self):
            if not self.authorized():
                return
            if self.path != '/api/discover':
                return self.reply(404, {'error': 'Not found'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 40000:
                    return self.reply(413, {'error': 'Request exceeds size limit or is empty'})
                if self.headers.get_content_type() != 'application/json':
                    return self.reply(415, {'error': 'Use application/json'})
                row = json.loads(self.rfile.read(length))
                if not isinstance(row, dict):
                    raise ValueError('Expected a contact object')
                if not isinstance(row.get('linkedin_url'), str) or not row['linkedin_url'].strip() or len(row['linkedin_url']) > 500:
                    raise ValueError('A LinkedIn profile URL is required')
                for key in ('name', 'company', 'domain', 'website'):
                    if not isinstance(row.get(key, ''), str) or len(row.get(key, '')) > 500:
                        raise ValueError('Optional details must be text under 500 characters')
                include_inferred = row.get('include_inferred', False)
                if not isinstance(include_inferred, bool):
                    raise ValueError('include_inferred must be a boolean')
                sources = row.get('sources', [])
                if not isinstance(sources, list) or len(sources) > 8 or any(not isinstance(s, str) or len(s) > 2000 for s in sources):
                    raise ValueError('Provide at most eight public source URLs')
                host = domain(row['domain']) if row.get('domain') else ''
                result = lookup_profile(row['linkedin_url'], company=row.get('company', ''), name=row.get('name', ''),
                                        email_domain=host, website=row.get('website', ''),
                                        sources=sources, path=db_path, include_inferred=include_inferred)
                self.reply(200, result)
            except (ValueError, TypeError, UnicodeError) as exc:
                self.reply(400, {'error': str(exc)})
            except Exception:
                self.reply(500, {'error': 'Research failed; check the local engine configuration'})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-open', action='store_true', help='Do not open the local interface automatically')
    parser.add_argument('--origin', action='append', default=[], help='Optional exact GitHub Pages origin, e.g. https://YOURNAME.github.io')
    args = parser.parse_args()
    origins = {f'http://127.0.0.1:{args.port}', f'http://localhost:{args.port}'}
    for value in args.origin:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.netloc or parsed.path not in ('', '/') or parsed.query or parsed.fragment or parsed.username or parsed.password:
            parser.error('--origin must be an HTTPS origin without a path')
        origins.add(value.rstrip('/'))
    token = secrets.token_urlsafe(32)
    db = Path.home() / '.local' / 'share' / 'leadfinder' / 'leadfinder.db'
    db.parent.mkdir(parents=True, exist_ok=True)
    server = HTTPServer(('127.0.0.1', args.port), handler(token, origins, db))
    server.timeout = 120
    print(f'Open http://127.0.0.1:{args.port} then Research settings.\nAccess token: {token}', flush=True)
    if not args.no_open:
        # Fragment is not sent in HTTP requests. The interface immediately removes
        # it from browser history and keeps the token only in memory.
        webbrowser.open(f'http://127.0.0.1:{args.port}/#token={token}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

