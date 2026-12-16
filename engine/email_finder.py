import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from company_finder import company_key, domain, identity, linkedin, structured_people, text_context, official_site_candidates, site_matches_company
from config import TTL
from version import VERSION
from database import connect
from evidence import BLOCKED, current, valid_work_email
from known_examples import COMPANIES, EMPLOYER_SCOPED_PROFILES, PROFILES, SENT_PATTERNS
from mail_checks import routing, syntax
from pattern_detector import PATTERNS, detect, name_parts, normalize, variants
from search_providers import PublicWeb, employer_matches, search_public

EMAIL = re.compile(r"[\w.%+\-]+@[a-z0-9.-]+\.[a-z]{2,63}", re.I)
CONFIRMED = "Previously confirmed"
PUBLIC = "Publicly sourced"
STRONG = "Strong pattern inference"
WEAK = "Weak pattern inference"
GUESS = "Unverified guess"
MISSING = "Not found"
INVALID = "Invalid"
PIPELINE_VERSION = VERSION


def fresh(stamp, days):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(
        stamp.replace(" ", "T")).replace(tzinfo=timezone.utc)).total_seconds() < days * 86400


def addresses(soup):
    for node in soup.find_all(["script", "style", "template"]):
        node.decompose()
    blocks = []
    for node in soup.find_all(["li", "p", "tr", "article", "section", "div"]):
        hrefs = [unquote(a.get("href", "").split("?")[0])
                 for a in node.find_all("a", href=re.compile("^mailto:", re.I), limit=4)]
        visible = node.get_text(" ", strip=True)
        # Long single-person cards are useful; large directories with multiple
        # addresses are excluded below rather than attributed to one person.
        if len(visible) > 4000:
            continue
        emails = {match.lower() for match in EMAIL.findall(" ".join([visible] + hrefs))}
        if len(emails) == 1:
            blocks.append((emails.pop(), visible))
    # Inspect a mail link's immediate preceding heading when the markup has
    # no shared card container. Do not scan arbitrary preceding page text.
    for link in soup.find_all("a", href=re.compile("^mailto:", re.I)):
        address = unquote(link.get("href", "").split("?", 1)[0])[7:].lower()
        if not syntax(address):
            continue
        scope = link.parent
        if scope.name in {"body", "html", "[document]"}:
            scope = link
        previous = scope.find_previous_sibling()
        if previous and previous.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            visible = previous.get_text(" ", strip=True) + " " + scope.get_text(" ", strip=True)
            if len(visible) <= 4000:
                blocks.append((address, visible))
    return list(dict.fromkeys(blocks))


def examples_from_people(people, source, host, company):
    for person in people:
        employer = person.get("worksFor")
        if not isinstance(employer, dict) or company_key(str(employer.get("name", ""))) != company_key(company):
            continue
        value = person.get("email")
        name = person.get("name")
        if isinstance(value, str) and isinstance(name, str) and len(name_parts(name)) >= 2:
            email = syntax(value.removeprefix("mailto:"))
            if email and email.lower().endswith("@" + host):
                yield name, email, source


def search(name, profile, company="", website="", email_domain="", sources=(),
           manual=(), confirmed="", refresh=False, provider=None, dns_check=routing, path=None):
    name, company, website = name.strip(), company.strip(), website.strip()
    profile = linkedin(profile)
    if len(name_parts(name)) < 2:
        raise ValueError("Enter the person's full name.")
    explicit_domain = bool(email_domain)
    if website and "://" not in website:
        website = "https://" + website
    if website:
        domain(website)
    email_domain = domain(email_domain) if email_domain else ""
    new_sources = bool(sources)
    sources = [s.strip() for s in sources if s.strip()]
    slug = profile.strip("/").split("/")[-1]
    seeded_person = PROFILES.get(slug)
    scoped = EMPLOYER_SCOPED_PROFILES.get(slug)
    if scoped and company_key(company) == normalize(scoped[1]):
        seeded_person = scoped[0]
    canonical_name = " ".join(name_parts(name))
    if seeded_person and " ".join(name_parts(seeded_person)) == canonical_name:
        for employer, (host, employees) in COMPANIES.items():
            for employee, address in employees:
                if employee == seeded_person and (not company or company_key(company) == company_key(employer)):
                    company = company or employer
                    if not email_domain or email_domain == host:
                        email_domain = host
                        confirmed = confirmed or address
    with connect(path) as db:
        previous = db.execute("SELECT * FROM contacts WHERE linkedin_url=?", (profile,)).fetchone()
        saved = json.loads(previous["result"]) if previous else {}
        if previous and saved.get("pipeline_version") == PIPELINE_VERSION and not refresh and not (sources or manual) and (not confirmed or (saved.get("candidates") and saved["candidates"][0]["email"] == confirmed)) and (
            not company or company_key(company) == company_key(saved["company"])
        ) and (not website or website == saved["website"]) and (
            not email_domain or email_domain == saved["domain"]
        ) and fresh(previous["updated_at"], TTL["employment"]) and (
            not saved["domain"] or fresh(saved["checked"], TTL["validation"])
        ):
            log(db, previous["id"], saved, True)
            return apply_feedback(dict(saved, cache=True), db)
        if previous and (not company or company_key(company) == company_key(saved["company"])):
            employment_fresh = fresh(previous["updated_at"], TTL["employment"])
            if employment_fresh:
                sources = sources or saved.get("research_urls", [])
                company = company or saved["company"]
                website = website or saved["website"]
            if company and not email_domain and not refresh and fresh(saved["checked"], TTL["company"]):
                email_domain = saved["domain"]
        company_row = None
        if company and not email_domain:
            evidence_domains = {row["email"].split("@")[1] for row in current(db, profile, company)
                                if row["status"] not in BLOCKED}
            if len(evidence_domains) == 1:
                email_domain = evidence_domains.pop()
        if company:
            found = [row for row in db.execute("SELECT * FROM companies ORDER BY updated_at DESC")
                     if company_key(row["company_name"]) == company_key(company)]
            if len(found) == 1 and not refresh and fresh(found[0]["updated_at"], TTL["company"]):
                company_row = found[0]
                website = website or company_row["website"] or ""
                email_domain = email_domain or company_row["email_domain"]

    # Refresh DNS independently while the employment and source evidence remain fresh.
    if (previous and saved.get("pipeline_version") == PIPELINE_VERSION and not refresh and not new_sources and not manual and
            fresh(previous["updated_at"], TTL["employment"]) and
            saved["domain"] and email_domain == saved["domain"] and website == saved["website"]
            and company_key(company) == company_key(saved["company"]) and
            (not confirmed or saved["candidates"] and saved["candidates"][0]["email"] == confirmed)):
        valid, mx, detail = dns_check(email_domain)
        original = saved["candidates"][0]["status"] if saved["candidates"] else MISSING
        status = INVALID if valid is False or mx is False else original
        saved.update(checked=datetime.now(timezone.utc).isoformat(), routing=detail,
                     domain_valid=valid, mx_valid=mx, status=status)
        with connect(path) as db:
            db.execute("UPDATE contacts SET result=? WHERE id=?",
                       (json.dumps(saved), previous["id"]))
            db.execute("""UPDATE contact_emails SET domain_valid=?, mx_valid=?,
                       last_checked=CURRENT_TIMESTAMP WHERE contact_id=?""",
                       (valid, mx, previous["id"]))
            log(db, previous["id"], saved, True)
        with connect(path) as db:
            return apply_feedback(dict(saved, cache=True), db)

    provider = provider or PublicWeb()
    pages, people, errors, seen = [], [], [], set()
    employer_source = ""
    indexed_employer = ""
    endpoint = os.getenv("LEADFINDER_SEARCH_URL")
    if endpoint and not company and not confirmed:
        try:
            matches = employer_matches(search_public(endpoint, f'"{name}" "{profile.rstrip("/")}"'),
                                       name, profile)
            if len(matches) == 1:
                indexed_employer, employer_source = matches[0]
            elif matches:
                errors.append("Conflicting employer results. Enter the current employer.")
        except (OSError, ValueError) as exc:
            errors.append(f"Public search: {exc}")
    if endpoint and company and not confirmed:
        try:
            for _, url, _ in search_public(endpoint, f'"{name}" "{company}" work email'):
                if urlsplit(url).hostname not in {"linkedin.com", "www.linkedin.com"}:
                    sources.append(url)
                if len(sources) >= 6:
                    break
        except (OSError, ValueError) as exc:
            errors.append(f"Public search: {exc}")
    queue = list(dict.fromkeys(sources + ([website] if website else [])))[:8]
    company_pages = 4 if company_row and not new_sources else 0
    while queue and len(seen) < 10:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            source, html = provider.fetch(url)
            soup = BeautifulSoup(html, "html.parser")
            entries = list(structured_people(soup))
            pages.append((source, soup, entries))
            people.extend(entries)
            if website and domain(source) == domain(website) and company_pages < 4:
                for link in soup.select("a[href]"):
                    target = urljoin(source, link["href"]).split("#")[0]
                    if target in seen or target in queue:
                        continue
                    if urlsplit(target).hostname != urlsplit(source).hostname:
                        continue
                    if re.search(r"/(?:about|team|leadership|contact|people|company)(?:[-/]|$)",
                                 urlsplit(target).path, re.I):
                        queue.append(target)
                        company_pages += 1
                        if company_pages >= 4:
                            break
        except (OSError, ValueError, LookupError) as exc:
            errors.append(f"{url}: {exc}")
    matched_company, matched_site, title = identity(people, name, profile)
    if company and matched_company and company_key(company) != company_key(matched_company):
        errors.append(f"Employer conflict: public evidence names {matched_company}; continuing with requested employer {company}.")
        title = ""
    if not company:
        company = matched_company or indexed_employer
    if not website and company and company_key(company) == company_key(matched_company) and matched_site:
        try:
            domain(matched_site)
            website = matched_site
        except ValueError:
            pass
    if company_key(company) != company_key(matched_company):
        title = ""
    if not email_domain and company:
        for employer, (host, _) in {**SENT_PATTERNS, **COMPANIES}.items():
            if company_key(company) == company_key(employer):
                email_domain = host
                break
    if not email_domain and company:
        published_domains = set()
        for person in people:
            employer = person.get("worksFor")
            address = person.get("email")
            if (isinstance(employer, dict) and isinstance(address, str)
                    and company_key(str(employer.get("name", ""))) == company_key(company)):
                parsed = syntax(address.removeprefix("mailto:"))
                if parsed:
                    try:
                        published_domains.add(domain(parsed.rsplit("@", 1)[1]))
                    except ValueError:
                        continue
        if len(published_domains) == 1:
            email_domain = published_domains.pop()
    if company and not explicit_domain:
        with connect(path) as db:
            evidence_domains = {row["email"].split("@")[1] for row in current(db, profile, company)
                                if row["status"] not in BLOCKED}
        if not email_domain and len(evidence_domains) == 1:
            email_domain = evidence_domains.pop()
    if company and not email_domain:
        with connect(path) as db:
            employee_domains = {row[0].rsplit("@", 1)[1] for row in db.execute(
                """SELECT e.email,i.employer FROM imported_identities i JOIN address_evidence e
                ON i.profile=e.profile AND i.employer=e.employer
                WHERE e.status IN ('Provider supplied','Previously confirmed')
                AND e.id=(SELECT max(id) FROM address_evidence WHERE profile=e.profile
                          AND employer=e.employer AND email=e.email)
                AND e.created_at>=datetime('now',?)""",
                (f"-{TTL['pattern']} days",)) if company_key(row[1]) == company_key(company)}
        if len(employee_domains) == 1:
            email_domain = employee_domains.pop()
    domain_source = ""
    if not email_domain and not website and company and endpoint:
        try:
            options = official_site_candidates(search_public(endpoint, f'"{company}" official website'), company)
            validated = {}
            for candidate_site in options[:3]:
                try:
                    source, html = provider.fetch(candidate_site)
                    page = BeautifulSoup(html, "html.parser")
                    # Validate the result on the actual page; ambiguous roots
                    # remain unresolved rather than selecting the first hit.
                    page_title = page.title.get_text(" ", strip=True) if page.title else ""
                    if site_matches_company(page, company):
                        validated[domain(source)] = (source, page)
                except (OSError, ValueError, LookupError) as exc:
                    errors.append(f"Company website lookup: {exc}")
            if len(validated) == 1:
                email_domain, (website, page) = next(iter(validated.items()))
                domain_source = website
                pages.append((website, page, list(structured_people(page))))
            elif validated:
                errors.append("Multiple company websites matched; provide the official website.")
        except (OSError, ValueError) as exc:
            errors.append(f"Company website search: {exc}")
    if not email_domain and website:
        email_domain = domain(website)
    context_sources = [source for source, soup, _ in pages if text_context(soup, name, company)]
    result = {"pipeline_version": PIPELINE_VERSION, "name": name, "profile": profile, "company": company,
              "website": website, "title": title, "domain": email_domain,
              "status": MISSING, "candidates": [], "sources": list(dict.fromkeys(([employer_source] if employer_source else []) + context_sources + ([domain_source] if domain_source else []))), "pattern": "",
              "checked": datetime.now(timezone.utc).isoformat(), "errors": errors,
              "research_urls": sources, "routing": "Not checked", "domain_valid": None, "mx_valid": None}
    if not company or not email_domain:
        result["message"] = ("Enter the person's company name or add a public source." if not company
                             else "Enter the company's website or business email domain.")
        return result

    domain_valid, mx_valid, detail = dns_check(email_domain)
    result.update(routing=detail, domain_valid=domain_valid, mx_valid=mx_valid)
    examples = [entry for entry in manual if syntax(entry[1])]
    for employer, (host, employees) in COMPANIES.items():
        if company_key(company) == company_key(employer) and host == email_domain:
            examples.extend((employee, address, "User-provided") for employee, address in employees)
    for employer, (host, employees) in SENT_PATTERNS.items():
        if company_key(company) == company_key(employer) and host == email_domain:
            examples.extend((employee, address, "Gmail Sent, delivery unconfirmed")
                            for employee, address in employees)
    exact = {}
    for source, soup, entries in pages:
        for employee, address, evidence in examples_from_people(entries, source, email_domain, company):
            examples.append((employee, address, evidence))
            if " ".join(name_parts(employee)) == canonical_name:
                exact[address.lower()] = (source, f"{employee} · {company}")
        for address, visible in addresses(soup):
            text = " ".join(name_parts(visible))
            local = address.split("@")[0]
            matches = any(local in variants(name, pattern) for pattern in PATTERNS)
            if (address.endswith("@" + email_domain) and matches and
                    re.search(r"(?<!\w)" + re.escape(canonical_name) + r"(?!\w)", text)
                    and syntax(address)):
                exact[address] = (source, f"{name} · {company} · {address}")
                examples.append((name, address, source))
    with connect(path) as db:
        if not company_row or company_row["email_domain"] != email_domain:
            matches = [row for row in db.execute("SELECT * FROM companies WHERE email_domain=? ORDER BY updated_at DESC, id", (email_domain,))
                       if company_key(row["company_name"]) == company_key(company)]
            company_row = matches[0] if matches else None
        if company_row:
            company = company_row["company_name"]
            result["company"] = company
            patterns = db.execute("SELECT * FROM email_patterns WHERE company_id=?",
                                  (company_row["id"],)).fetchall()
            for item in patterns:
                if fresh(item["last_checked"], TTL["pattern"]):
                    examples.extend(json.loads(item["supporting_examples"]))
    with connect(path) as db:
        imported = db.execute("""SELECT i.full_name,e.email,e.source,e.employer FROM imported_identities i
            JOIN address_evidence e ON e.profile=i.profile AND e.employer=i.employer
            WHERE e.status NOT IN ('Bounced','Wrong person','Previous employer')
            AND e.id=(SELECT max(id) FROM address_evidence WHERE profile=e.profile
                      AND employer=e.employer AND email=e.email)
            AND e.created_at >= datetime('now', ?)""",
            (f"-{TTL['pattern']} days",)).fetchall()
        examples.extend((row["full_name"], row["email"], "Imported provider example")
                        for row in imported if company_key(row["employer"]) == company_key(company)
                        and row["email"].endswith("@" + email_domain))
    patterns = detect(list(dict.fromkeys(tuple(item) for item in examples)), email_domain)
    confirmed = confirmed.strip()
    if confirmed:
        confirmed = syntax(confirmed)
        if not confirmed or not confirmed.lower().endswith("@" + email_domain):
            raise ValueError("The confirmed address must use the specified business domain.")
    if not confirmed and saved.get("status") == CONFIRMED and saved.get("domain") == email_domain and (
        company_key(saved["company"]) == company_key(company)
    ):
        confirmed = saved["candidates"][0]["email"]

    def add(email, status, source="", evidence=""):
        if not valid_work_email(email) or any(item["email"] == email for item in result["candidates"]):
            return
        if status != CONFIRMED and any(address.lower() == email.lower() and
               " ".join(name_parts(employee)) != canonical_name
               for employee, address, _ in examples):
            return
        result["candidates"].append(dict(email=email, status=status, source=source, evidence=evidence))

    if confirmed:
        add(confirmed, CONFIRMED, evidence="Confirmed by the user")
    for email, (source, evidence) in exact.items():
        add(email, PUBLIC, source, evidence)
    strength = {STRONG: 0, WEAK: 1, GUESS: 2}
    ranked = sorted(patterns, key=lambda item: strength[pattern_status(item[1])])
    if not ranked and not result["candidates"]:
        ranked = [(key, []) for key in ("first.last", "flast")]
    # Round-robin the leading form from each observed pattern before adding
    # compound-surname variants, so one weak pattern cannot fill every slot.
    forms = []
    for pattern, support in ranked:
        status = pattern_status(support)
        people_count = len({" ".join(name_parts(n)) for n, _, _ in support})
        limit = 1 if status == GUESS else 2 if status == WEAK and people_count < 2 else 3
        forms.append((pattern, status, variants(name, pattern)[:limit]))
    for offset in range(3):
        for pattern, status, locals_ in forms:
            if offset < len(locals_) and len(result["candidates"]) < 3:
                add(locals_[offset] + "@" + email_domain, status, evidence=pattern)
    result["candidates"] = result["candidates"][:3]
    result["pattern"] = patterns[0][0] if patterns else ""
    result["sources"] = list(dict.fromkeys(
        result["sources"] + [item["source"] for item in result["candidates"] if item["source"]] +
        [s for _, support in patterns for _, _, s in support if s.startswith(("https://", "http://"))]
    ))
    result["status"] = result["candidates"][0]["status"] if result["candidates"] else MISSING
    if domain_valid is False or mx_valid is False:
        result["status"] = INVALID
    save(result, patterns, path)
    with connect(path) as db:
        return apply_feedback(result, db)


def apply_feedback(result, db):
    if not result["domain"]:
        return result
    feedback = current(db, result["profile"], result["company"])
    blocked = {row["email"] for row in feedback if row["status"] in BLOCKED}
    additions = [dict(email=row["email"], status=row["status"], source="",
                      evidence=row["source"])
                 for row in feedback if row["status"] not in BLOCKED
                 and row["email"].endswith("@" + result["domain"])]
    candidates = {}
    for item in sorted(additions + result["candidates"], key=lambda item: item["status"] != CONFIRMED):
        if item["email"].lower() not in blocked:
            candidates.setdefault(item["email"].lower(), item)
    order = {CONFIRMED: 0, PUBLIC: 1, "Provider supplied": 2, STRONG: 3, WEAK: 4, GUESS: 5}
    ranked = sorted(candidates.values(), key=lambda item: order.get(item["status"], 6))[:3]
    status = INVALID if result["status"] == INVALID else ranked[0]["status"] if ranked else MISSING
    return dict(result, candidates=ranked, status=status)


def pattern_status(support):
    public = {(normalize(n), e.lower()) for n, e, source in support
              if source.startswith(("http://", "https://"))}
    return STRONG if len(public) >= 2 and len({s for _, _, s in support if s.startswith(("http://", "https://"))}) >= 2 else WEAK if support else GUESS


def log(db, contact_id, result, cached):
    db.execute("""INSERT INTO search_history
               (contact_id,result_status,cache_hit,error_message) VALUES (?,?,?,?)""",
               (contact_id, result["status"], cached, "\n".join(result["errors"])))


def save(result, patterns, path):
    with connect(path) as db:
        existing = [row for row in db.execute("SELECT * FROM companies WHERE email_domain=? ORDER BY updated_at DESC, id", (result["domain"],))
                    if company_key(row["company_name"]) == company_key(result["company"])]
        if existing:
            result["company"] = existing[0]["company_name"]
        db.execute("""INSERT INTO companies(company_name,website,email_domain) VALUES (?,?,?)
                   ON CONFLICT(company_name,email_domain) DO UPDATE SET website=excluded.website,
                   updated_at=CURRENT_TIMESTAMP""",
                   (result["company"], result["website"], result["domain"]))
        company_id = db.execute("SELECT id FROM companies WHERE company_name=? AND email_domain=?",
                                (result["company"], result["domain"])).fetchone()[0]
        for pattern, support in patterns:
            db.execute("""INSERT INTO email_patterns
               (company_id,pattern,supporting_examples,source_urls,confidence_status) VALUES (?,?,?,?,?)
               ON CONFLICT(company_id,pattern) DO UPDATE SET supporting_examples=excluded.supporting_examples,
               source_urls=excluded.source_urls,confidence_status=excluded.confidence_status,
               last_checked=CURRENT_TIMESTAMP""",
               (company_id, pattern, json.dumps(support), json.dumps([x[2] for x in support]),
                pattern_status(support)))
        db.execute("""INSERT INTO contacts(full_name,linkedin_url,company_id,job_title,source_url,result)
                   VALUES (?,?,?,?,?,?) ON CONFLICT(linkedin_url) DO UPDATE SET
                   full_name=excluded.full_name,company_id=excluded.company_id,job_title=excluded.job_title,
                   source_url=excluded.source_url,result=excluded.result,updated_at=CURRENT_TIMESTAMP""",
                   (result["name"], result["profile"], company_id, result["title"],
                    next(iter(result["sources"]), ""), json.dumps(result)))
        cid = db.execute("SELECT id FROM contacts WHERE linkedin_url=?", (result["profile"],)).fetchone()[0]
        db.execute("DELETE FROM contact_emails WHERE contact_id=?", (cid,))
        for item in result["candidates"]:
            db.execute("""INSERT INTO contact_emails (contact_id,email,confidence_status,source_url,
                       supporting_evidence,syntax_valid,domain_valid,mx_valid) VALUES (?,?,?,?,?,?,?,?)""",
                       (cid, item["email"], item["status"], item["source"], item["evidence"],
                        True, result["domain_valid"], result["mx_valid"]))
        log(db, cid, result, False)

