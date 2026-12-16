"""Local address evidence, scoped to a profile and employer."""
import csv
import io
import re

from company_finder import company_key, domain, linkedin
from database import connect
from mail_checks import syntax
from pattern_detector import normalize

STATUSES = ("Provider supplied", "Previously confirmed", "Wrong person",
            "Bounced", "Previous employer")
BLOCKED = set(STATUSES[2:])
GENERIC = {"noreply", "no", "donotreply", "notifications", "newsletter", "info", "sales", "careers", "jobs", "recruiting", "privacy", "support",
           "press", "contact", "hello", "team", "admin", "hr", "office", "billing"}


def valid_work_email(value):
    email = syntax(value)
    if not email:
        return None
    local, host = email.lower().split("@")
    if GENERIC.intersection(re.split(r"[._+\-]", local)):
        return None
    try:
        domain(host)
    except ValueError:
        return None
    return email.lower()


def record(profile, company, email, status, source, path=None):
    profile = linkedin(profile)
    company = normalize(company.strip())
    email = valid_work_email(email.strip())
    if not company or not email or status not in STATUSES:
        raise ValueError("Enter an employer, a named work address and a valid evidence status.")
    with connect(path) as db:
        db.execute("""INSERT INTO address_evidence(profile,employer,email,status,source)
            VALUES (?,?,?,?,?)""", (profile, company, email, status, source.strip()))


def import_csv(content, path=None):
    rows = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not {"linkedin_url", "company", "email"}.issubset(rows.fieldnames or []):
        raise ValueError("CSV needs linkedin_url, company and email columns.")
    valid, identities, errors = [], [], []
    for i, row in enumerate(rows, 2):
        try:
            email = valid_work_email(row["email"] or "")
            company = normalize((row["company"] or "").strip())
            profile = linkedin(row["linkedin_url"] or "")
            if not company or not email:
                raise ValueError()
            full_name = (row.get("full_name") or row.get("name") or "").strip()
            if full_name:
                identities.append((profile, company, full_name))
            valid.append((profile, company, email, STATUSES[0],
                          (row.get("source") or "Imported provider result").strip()))
        except ValueError:
            errors.append(i)
    with connect(path) as db:
        db.executemany("""INSERT INTO imported_identities(profile,employer,full_name)
            VALUES (?,?,?) ON CONFLICT(profile,employer) DO UPDATE SET full_name=excluded.full_name""",
            identities)
        before = db.total_changes
        db.executemany("""INSERT INTO address_evidence(profile,employer,email,status,source)
            SELECT ?,?,?,?,? WHERE NOT EXISTS (
            SELECT 1 FROM address_evidence WHERE profile=? AND employer=? AND email=?)""",
            [row + row[:3] for row in valid])
        return db.total_changes - before, errors


def current(db, profile, company):
    rows = db.execute("SELECT * FROM address_evidence WHERE profile=? ORDER BY id DESC", (profile,)).fetchall()
    latest = {}
    for row in rows:
        if company_key(row["employer"]) == company_key(company):
            latest.setdefault(row["email"], row)
    return list(latest.values())
