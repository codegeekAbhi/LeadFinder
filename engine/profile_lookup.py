"""LinkedIn URL-first discovery with evidence-only email results.

No restricted LinkedIn fetches or slug-to-name guesses. Supported addresses are
returned by default; observed patterns require explicit include_inferred opt-in
and remain unverified. Public search needs an operator-configured endpoint.
"""
import json
import os
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from company_finder import company_key, domain, linkedin, structured_people
from config import TTL
from database import connect
from discover import discover, empty
from email_finder import fresh
from evidence import BLOCKED, valid_work_email
from pattern_detector import name_parts
from search_providers import PublicWeb, search_public
from selection import choose_primary

SUPPORTED = {'VERIFIED', 'PUBLICLY_DOCUMENTED'}


def same_profile(url, profile):
    try:
        return linkedin(url) == profile
    except (ValueError, TypeError, AttributeError):
        return False


def person_key(value):
    return ' '.join(name_parts(value))


def indexed_context(results, profile):
    """Parse identity only from search results for the exact profile URL."""
    contexts = []
    for title, url, snippet in results:
        if not same_profile(url, profile):
            continue
        title = re.sub(r'\s*[|–—-]\s*LinkedIn\s*$', '', title, flags=re.I)
        parts = re.split(r'\s+[-–—|]\s+', title, maxsplit=1)
        if len(parts) != 2 or len(name_parts(parts[0])) < 2:
            continue
        name, headline = parts[0].strip(), parts[1].strip()
        if re.search(r"\b(former|previous|previously|ex)\b", headline, re.I):
            continue
        roles = r"\b(role|manager|director|engineer|founder|president|officer|consultant|leader|seeking|student|head|chief|counsel|specialist|advisor|executive|developer|staff|scientist|ceo|cto|cfo|vp)\b"
        employers = []
        for segment in re.split(r"\s*[|•]\s*", headline):
            match = re.search(r"(?:\bat\b|@)\s+(.+)", segment, re.I)
            if match:
                value = re.split(r"\s+[-–—]\s+", match[1], maxsplit=1)[0].strip(' .')
                employers.append(value)
            elif segment and not re.search(roles, segment, re.I) and segment.casefold() not in {'remote','united states','united kingdom','linkedin'}:
                employers.append(segment.strip())
        employers = list(dict.fromkeys(value for value in employers if 0 < len(value) <= 150))
        for employer in employers or ['']:
            contexts.append(dict(name=name, company=employer, website='', source=url,
                                 evidence='Exact-profile public search title; employment may be outdated'))
    return contexts


def structured_context(people, profile, source):
    for person in people:
        links = person.get('sameAs', [])
        links = links if isinstance(links, list) else [links]
        if not any(same_profile(url, profile) for url in links):
            continue
        name = person.get('name', '')
        employer = person.get('worksFor')
        if not isinstance(name, str) or len(name_parts(name)) < 2 or not isinstance(employer, dict):
            continue
        company = employer.get('name', '')
        if not isinstance(company, str) or not company.strip():
            continue
        website = employer.get('url', '')
        try:
            domain(website)
        except (ValueError, TypeError, AttributeError):
            website = ''
        yield dict(name=name, company=company.strip(), website=website, source=source,
                   evidence='Public structured Person data links the exact profile to the employer')


def local_context(profile, path):
    contexts = []
    with connect(path) as db:
        row = db.execute('SELECT full_name,result,updated_at FROM contacts WHERE linkedin_url=?', (profile,)).fetchone()
        if row and fresh(row['updated_at'], TTL['employment']):
            saved = json.loads(row['result'])
            if saved.get('company'):
                contexts.append(dict(name=row['full_name'], company=saved['company'],
                                     website=saved.get('website', ''), source='',
                                     evidence='Recent local contact record; employment not independently rechecked'))
        # Imports without recent, non-suppressed address evidence do not establish
        # enough employment context for a URL-only lookup.
        rows = db.execute('''SELECT i.full_name,i.employer,e.status,e.created_at
            FROM imported_identities i JOIN address_evidence e
            ON i.profile=e.profile AND i.employer=e.employer
            WHERE i.profile=? AND e.id=(SELECT max(id) FROM address_evidence
              WHERE profile=e.profile AND employer=e.employer AND email=e.email)''', (profile,)).fetchall()
        for row in rows:
            if row['status'] not in BLOCKED and fresh(row['created_at'], TTL['employment']):
                contexts.append(dict(name=row['full_name'], company=row['employer'], website='', source='',
                                     evidence='Recent imported contact; provider evidence is not confirmation'))
    return contexts


def consensus(contexts, name='', company=''):
    """Explicit hints filter evidence; conflicting matches never pick a winner."""
    eligible = [c for c in contexts if (not name or person_key(c['name']) == person_key(name))
                and (not company or not c['company'] or company_key(c['company']) == company_key(company))]
    names = {person_key(c['name']) for c in eligible}
    companies = {company_key(c['company']) for c in eligible if c['company']}
    if not name and len(names) == 1:
        name = eligible[0]['name']
    if not company and len(companies) == 1:
        company = next(c['company'] for c in eligible if c['company'])
    site = ''
    sites = {c['website'] for c in eligible if c.get('website') and c['company']
             and company_key(c['company']) == company_key(company)}
    if len(sites) == 1:
        site = sites.pop()
    return name, company, site, len(names) > 1 or len(companies) > 1


def evidence_only(result, include_inferred=False):
    """Return supported evidence by default; observed patterns require opt-in."""
    output = dict(result)
    supported, inferred, withheld = [], [], 0
    candidates = ([{k: result.get(k, '') for k in ('email', 'status', 'source', 'evidence', 'method', 'smtp')}]
                  if result.get('email') else []) + list(result.get('alternatives', []))
    seen = set()
    for item in candidates:
        address = item.get('email')
        if not isinstance(address, str) or address.lower() in seen:
            continue
        seen.add(address.lower())
        if not isinstance(item.get('smtp'), dict):
            item = dict(item)
            item.pop('smtp', None)
        if not valid_work_email(address) or item.get('smtp', {}).get('status') == 'REJECTED':
            withheld += 1
        elif item.get('status') in SUPPORTED and (item['status'] != 'PUBLICLY_DOCUMENTED' or urlsplit(item.get('source', '')).scheme in {'https', 'http'}):
            supported.append(dict(item))
        elif include_inferred and item.get('status') == 'INFERRED':
            inferred.append(dict(item))
        else:
            withheld += 1
    output.update(alternatives=[], documented_addresses=[], withheld_candidates=withheld,
                  inference_enabled=include_inferred)
    if result.get('status') == 'INVALID':
        output.update(email=None, source='', evidence='', method='')
        return output
    reasons = set(result.get('review_reasons', []))
    identity_blocked = (bool(reasons & {'employer_conflict', 'identity_conflict'})
                        or (result.get('review_required') and not reasons)
                        or (result.get('identity_review_required') and reasons != {'published_ambiguity'}))
    selected = choose_primary(supported, result.get('domain', ''))
    if not supported and inferred and not identity_blocked:
        # Pattern ranking is supplied by the discovery pipeline. This remains
        # explicitly INFERRED and never becomes confirmation after acceptance.
        selected = inferred[0]
    if selected and not identity_blocked:
        for field in ('email', 'status', 'source', 'evidence', 'method'):
            output[field] = selected.get(field, '')
        output['alternatives'] = [item for item in supported + inferred if item['email'] != selected['email']]
        output['identity_review_required'] = False
        reasons.discard('published_ambiguity')
        if selected['status'] == 'INFERRED':
            reasons.add('inferred_candidate')
            output.update(risky=True, delivery_risk=result.get('delivery_risk', 'not_checked'),
                          message='Unverified candidate inferred from an observed company pattern; recipient review required.')
        output.update(review_reasons=sorted(reasons), review_required=bool(reasons))
        return output
    for field in ('email', 'source', 'evidence', 'method'):
        output[field] = None if field == 'email' else ''
    if supported or identity_blocked:
        output.update(status='NEEDS_REVIEW', review_required=True, identity_review_required=True,
                      documented_addresses=supported,
                      message='Public addresses or employer evidence need review before choosing an email.')
    else:
        output.update(status='NOT_FOUND', message='No confirmed or named publicly documented work email was found. Unsupported guesses have been withheld.')
    return output


def lookup_profile(profile, name='', company='', website='', email_domain='', sources=(),
                   path=None, endpoint=None, provider=None, search_fn=None, include_inferred=False, **options):
    if not isinstance(include_inferred, bool):
        raise ValueError('include_inferred must be a boolean.')
    profile = linkedin(profile)
    name, company = name.strip(), company.strip()
    explicit_override = bool(company and (website or email_domain))
    if name and len(name_parts(name)) < 2:
        raise ValueError('When supplied, the name must include first and last name.')
    email_domain = domain(email_domain) if email_domain else ''
    if website:
        domain(website)
    provider = provider or PublicWeb()
    search_fn = search_fn or search_public
    endpoint = endpoint if endpoint is not None else os.getenv('LEADFINDER_SEARCH_URL', '')
    contexts, errors, research_sources = local_context(profile, path), [], list(sources)
    resolved_name, resolved_company, resolved_site, conflict = consensus(contexts, name, company)
    if endpoint:
        try:
            # Query the exact identifier, never a guessed name from the slug.
            hits = search_fn(endpoint, '"' + profile.rstrip('/') + '"')
            public_contexts = indexed_context(hits, profile)
            for _, url, _ in hits[:8]:
                if (urlsplit(url).hostname or '').lower().endswith('linkedin.com'):
                    continue
                if len(research_sources) >= 4:
                    break
                try:
                    source, html = provider.fetch(url)
                    people = list(structured_people(BeautifulSoup(html, 'html.parser')))
                    matches = list(structured_context(people, profile, source))
                    if matches:
                        public_contexts.extend(matches)
                        research_sources.append(source)
                except (OSError, ValueError, LookupError) as exc:
                    errors.append(f'Profile research: {exc}')
            if public_contexts:
                # Public and local disagreement must be resolved, rather than
                # blindly accepting a fresh local cache as current employment.
                contexts.extend(public_contexts)
                resolved_name, resolved_company, resolved_site, conflict = consensus(contexts, name, company)
        except (OSError, ValueError) as exc:
            errors.append(f'Profile search unavailable: {exc}')
    missing = []
    if not resolved_name:
        missing.append('name')
    if not resolved_company:
        missing.append('company')
    if missing:
        result = empty(profile, resolved_name, resolved_company, '')
        result.update(status='NEEDS_DETAILS', missing_fields=missing, errors=errors,
                      identity_evidence=contexts, search_configured=bool(endpoint),
                      message=('Conflicting identity or employer evidence; confirm the missing details.' if conflict else
                               'The profile could not be resolved from available evidence. Add only the missing details, or configure public search in the engine.'))
        return result
    result = discover(profile, resolved_company, resolved_name, website=website or resolved_site,
                      sources=research_sources, path=path, provider=provider,
                      email_domain=email_domain, employer_override=explicit_override, **options)
    result.setdefault('errors', []).extend(errors)
    result.update(identity_evidence=contexts, search_configured=bool(endpoint), missing_fields=[])
    if not result.get('domain') and not result.get('email'):
        result.update(status='NEEDS_DETAILS', missing_fields=['website'],
                      message='Name and employer were resolved, but the company website could not be established. Add the website to continue.')
        return result
    result = evidence_only(result, include_inferred=include_inferred)
    if conflict:
        result.update(email=None, status='NEEDS_REVIEW', review_required=True,
                      message='Conflicting public and local identity evidence needs review.')
    return result

