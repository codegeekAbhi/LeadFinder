"""Bounded public HTML research. Each connection is pinned to a checked IP."""
import http.client
import ipaddress
import socket
import time
import ssl
import certifi
from urllib.parse import urlsplit, urljoin
from urllib.robotparser import RobotFileParser
from typing import Protocol

AGENT = "LeadFinder"
LIMIT = 1_000_000


def public_url(value):
    u = urlsplit(value)
    if (u.scheme not in ("http", "https") or not u.hostname or u.username
            or u.password or u.port not in (None, 80 if u.scheme == "http" else 443)):
        raise ValueError("Use a public HTTP or HTTPS URL on its default port.")
    host = u.hostname.rstrip(".").lower()
    if "." not in host or host == "linkedin.com" or host.endswith(".linkedin.com"):
        raise ValueError("Use a public source outside LinkedIn.")
    return u


def request(url):
    u = public_url(url)
    host = u.hostname.rstrip(".")
    port = 443 if u.scheme == "https" else 80
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("Source resolves to a non-public address.")
    connection_type = (http.client.HTTPSConnection if u.scheme == "https"
                       else http.client.HTTPConnection)
    options = {"context": ssl.create_default_context(cafile=certifi.where())} if u.scheme == "https" else {}
    with_connection = connection_type(host, port, timeout=4, **options)
    address = next((a[4][0] for a in addresses if a[0] == socket.AF_INET), addresses[0][4][0])
    with_connection._create_connection = lambda _, *a, **kw: socket.create_connection(
        (address, port), *a, **kw)
    path = u.path or "/"
    if u.query:
        path += "?" + u.query
    try:
        with_connection.request("GET", path, headers={"User-Agent": AGENT})
        response = with_connection.getresponse()
        return response.status, response.headers, response.read(LIMIT + 1)
    finally:
        with_connection.close()


class ResearchProvider(Protocol):
    def fetch(self, url: str) -> tuple: ...


class PublicWeb:
    def __init__(self):
        self.robots = {}
        self.last_request = {}

    def _request(self, url):
        host = public_url(url).hostname
        time.sleep(max(0, 0.4 - (time.monotonic() - self.last_request.get(host, 0))))
        self.last_request[host] = time.monotonic()
        return request(url)

    def fetch(self, url):
        for _ in range(4):
            u = public_url(url)
            origin = f"{u.scheme}://{u.netloc}"
            if origin not in self.robots:
                status, _, body = self._request(origin + "/robots.txt")
                rules = RobotFileParser()
                if status == 200 and len(body) <= LIMIT:
                    rules.parse(body.decode("utf-8", "replace").splitlines())
                elif status in (404, 410):
                    rules.allow_all = True
                else:
                    rules.disallow_all = True
                self.robots[origin] = rules
            rules = self.robots[origin]
            if not rules.can_fetch(AGENT, url):
                raise ValueError("Source access is restricted by robots.txt.")
            delay = rules.crawl_delay(AGENT) or rules.crawl_delay("*") or 0
            if delay > 5:
                raise ValueError("Source requests a crawl delay above the lookup budget.")
            host = u.hostname
            time.sleep(max(0, delay - (time.monotonic() - self.last_request.get(host, 0))))
            status, headers, body = self._request(url)
            if status in (301, 302, 303, 307, 308) and headers.get("Location"):
                url = urljoin(url, headers["Location"])
                continue
            if status != 200 or len(body) > LIMIT:
                raise ValueError(f"Source unavailable or too large (HTTP {status}).")
            if headers.get_content_type() not in ("text/html", "application/xhtml+xml", "text/plain"):
                raise ValueError("Source is not HTML or plain text.")
            return url, body.decode(headers.get_content_charset() or "utf-8", "replace")
        raise ValueError("Too many redirects.")


def search_public(endpoint, query):
    """Use an authorized SearXNG JSON endpoint chosen by the user."""
    import json
    from urllib.parse import urlencode

    base = public_url(endpoint)
    if base.scheme != "https" or base.query or base.fragment:
        raise ValueError("Enter the HTTPS URL of a SearXNG instance with JSON enabled.")
    path = endpoint.rstrip("/")
    if not base.path.rstrip("/").endswith("/search"):
        path += "/search"
    status, _, body = request(path + "?" + urlencode({"q": query, "format": "json"}))
    if status != 200 or len(body) > LIMIT:
        raise ValueError(f"Search provider unavailable (HTTP {status}).")
    payload = json.loads(body)
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("Search provider returned an unexpected response.")
    return [(str(r.get("title", ""))[:200], r["url"], str(r.get("content", ""))[:350])
            for r in payload["results"][:10] if isinstance(r, dict)
            and isinstance(r.get("url"), str) and r["url"].startswith("https://")]



def employer_matches(results, name, profile):
    """Extract employer suggestions only from results for the exact profile."""
    from company_finder import linkedin
    from pattern_detector import normalize
    from re import split

    matches = {}
    for title, url, _ in results:
        try:
            if linkedin(url) != profile:
                continue
        except ValueError:
            continue
        parts = split(r"\s+[-–—|]\s+", title.strip())
        if len(parts) >= 2 and normalize(parts[0]) == normalize(name):
            employer = parts[1].strip()
            if employer and employer.casefold() != "linkedin":
                matches[normalize(employer)] = (employer, url)
    return list(matches.values())
