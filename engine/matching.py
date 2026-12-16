"""Deterministic local identity matching. Explicit identifiers never fall back."""
import json
import re

from company_finder import company_key, domain, linkedin
from database import connect
from evidence import valid_work_email
from pattern_detector import name_parts, normalize


def person_key(value):
    return " ".join(name_parts(value))


def identities(db):
    found = {}
    for row in db.execute("""SELECT full_name,linkedin_url,result,updated_at FROM contacts"""):
        data = json.loads(row["result"])
        found[(row["linkedin_url"], company_key(data["company"]))] = {
            "name": row["full_name"], "profile": row["linkedin_url"], "company": data["company"]}
    for row in db.execute("SELECT profile,employer,full_name FROM imported_identities ORDER BY id"):
        key = (row["profile"], company_key(row["employer"]))
        found.setdefault(key, {"name": row["full_name"], "profile": row["profile"], "company": row["employer"]})
    return list(found.values())


def match(email="", profile="", name="", company="", path=None):
    """Return a match only when the strongest supplied identifier is unambiguous."""
    with connect(path) as db:
        if email:
            address = valid_work_email(email.strip())
            if not address:
                return {"status": "INVALID", "reason": "invalid_work_email"}
            profiles = {row[0] for row in db.execute(
                "SELECT DISTINCT profile FROM address_evidence WHERE email=?", (address,))}
            profiles.update(row[0] for row in db.execute("""SELECT c.linkedin_url FROM contacts c
                JOIN contact_emails e ON e.contact_id=c.id WHERE lower(e.email)=?""", (address,)))
            # Suppressed or outdated evidence does not create an identity match.
            candidates = [row for row in identities(db) if row["profile"] in profiles]
            eligible = []
            from evidence import BLOCKED, current
            for candidate in candidates:
                evidence = current(db, candidate["profile"], candidate["company"])
                item = next((r for r in evidence if r["email"] == address), None)
                if item is not None and item["status"] not in BLOCKED:
                    eligible.append(candidate)
                elif item is None and db.execute("""SELECT 1 FROM contacts c
                    JOIN contact_emails e ON e.contact_id=c.id WHERE c.linkedin_url=?
                    AND lower(e.email)=? AND e.confidence_status='Publicly sourced'""",
                    (candidate["profile"], address)).fetchone():
                    eligible.append(candidate)
            candidates = eligible
        elif profile:
            try:
                canonical = linkedin(profile)
            except ValueError:
                return {"status": "INVALID", "reason": "invalid_linkedin_url"}
            candidates = [row for row in identities(db) if row["profile"] == canonical]
        elif name and company:
            candidates = [row for row in identities(db) if person_key(row["name"]) == person_key(name)
                          and company_key(row["company"]) == company_key(company)]
        else:
            return {"status": "INVALID", "reason": "name_requires_company"}
        if company:
            candidates = [row for row in candidates if company_key(row["company"]) == company_key(company)]
        if name:
            candidates = [row for row in candidates if person_key(row["name"]) == person_key(name)]
        unique = {(row["profile"], company_key(row["company"])): row for row in candidates}
        if not unique:
            return {"status": "UNMATCHED", "reason": "no_exact_local_match"}
        if len(unique) != 1:
            return {"status": "AMBIGUOUS", "reason": "multiple_local_identities"}
        return {"status": "MATCHED", **next(iter(unique.values()))}
