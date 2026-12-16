import json
import re
from urllib.parse import unquote, urlsplit
from pattern_detector import normalize

DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com",
             "aol.com", "proton.me", "protonmail.com", "live.com", "msn.com",
             "gmx.com", "mail.com", "yandex.com", "qq.com", "163.com"}


def linkedin(value):
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    u = urlsplit(value)
    slug = unquote(u.path).strip("/").casefold()
    if (u.scheme != "https" or u.netloc.lower() not in ("www.linkedin.com", "linkedin.com")
            or not re.fullmatch(r"in/[\w.-]+", slug)):
        raise ValueError("Enter a LinkedIn profile URL such as https://www.linkedin.com/in/name/.")
    return "https://www.linkedin.com/" + slug + "/"


def domain(value):
    u = urlsplit(value if "://" in value else "https://" + value)
    host = (u.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not DOMAIN.fullmatch(host) or host in FREE_MAIL or u.username or u.password:
        raise ValueError("Enter a professional company domain.")
    return host


def structured_people(soup):
    def walk(node):
        if isinstance(node, list):
            for item in node:
                yield from walk(item)
        elif isinstance(node, dict):
            if "Person" in [node.get("@type")] or (
                isinstance(node.get("@type"), list) and "Person" in node["@type"]
            ):
                yield node
            for value in node.values():
                yield from walk(value)
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            yield from walk(json.loads(script.string or ""))
        except (ValueError, RecursionError):
            continue


def identity(people, name, profile):
    exact, fallback = {}, []
    for person in people:
        if normalize(str(person.get("name", ""))).strip() != normalize(name).strip():
            continue
        employer = person.get("worksFor")
        if not isinstance(employer, dict) or not employer.get("name"):
            continue
        candidate = (employer["name"], employer.get("url", ""), str(person.get("jobTitle", "")))
        urls = person.get("sameAs", [])
        profiles = []
        for url in urls if isinstance(urls, list) else [urls]:
            if isinstance(url, str):
                try:
                    profiles.append(linkedin(url))
                except ValueError:
                    pass
        if profile in profiles:
            exact[candidate] = candidate
        elif not profiles:
            fallback.append(candidate)
    if exact:
        return next(iter(exact.values())) if len(exact) == 1 else ("", "", "")
    # A name-only match is usable only when no competing Person entry exists.
    return fallback[0] if len(fallback) == 1 else ("", "", "")


def company_key(value):
    words = re.sub(r"[^\w\s]", " ", normalize(value)).split()
    while words and words[-1] in {"inc", "incorporated", "llc", "ltd", "limited", "gmbh", "corp", "corporation", "pvt", "private"}:
        words.pop()
    return " ".join(words)


def text_context(soup, name, company):
    """Return contextual evidence only; never infer a mailbox or employer."""
    import re
    def tokens(value):
        return " ".join(re.findall(r"[^\W_]+", normalize(value)))
    values = [soup.title.get_text(" ", strip=True) if soup.title else ""]
    values.extend(str(tag.get("content", "")) for tag in soup.select(
        'meta[name="description"], meta[property="og:title"], meta[property="og:description"]'))
    person, employer = tokens(name), tokens(company_key(company))
    for value in values:
        text = " " + tokens(value) + " "
        if person and employer and " " + person + " " in text and " " + employer + " " in text:
            return value
    return ""


def company_mention(value, company):
    key = company_key(company)
    text = company_key(value)
    return bool(key and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text))


def site_matches_company(soup, company):
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if any(company_key(part) == company_key(company) for part in re.split(r"\s+[|–—-]\s+", title)):
        return True
    for tag in soup.select('meta[property="og:site_name"], meta[property="og:title"]'):
        if company_key(tag.get('content', '')) == company_key(company):
            return True
    # A description can corroborate a branded title, not turn a generic directory
    # mentioning a company into its official website.
    branded = title.casefold().startswith(company.strip().casefold() + ':')
    return branded and any(company_mention(tag.get('content', ''), company)
                           for tag in soup.select('meta[name="description"], meta[property="og:description"]'))


def official_site_candidates(results, company):
    """Admit root/locale pages with a brand title or explicit official-site claim."""
    candidates = {}
    for title, url, snippet in results:
        u = urlsplit(url)
        if (u.scheme != "https" or u.query or u.fragment
                or not re.fullmatch(r"/(?:[a-z]{2}(?:[-_][a-z]{2})?/?)?", u.path or '/', re.I)):
            continue
        try:
            host = domain(url)
        except ValueError:
            continue
        if host in {"linkedin.com", "facebook.com", "crunchbase.com", "wikipedia.org", "rocketreach.co"}:
            continue
        segments = re.split(r"\s+[|–—-]\s+", title)
        branded = any(company_key(part) == company_key(company) for part in segments)
        official_claim = company_mention(snippet, company) and re.search(r"\bofficial (?:website|site|homepage)\b", snippet, re.I)
        if branded or official_claim:
            candidates[host] = url
    return list(candidates.values())
