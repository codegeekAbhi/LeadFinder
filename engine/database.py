from contextlib import contextmanager
import sqlite3
from config import DB

SCHEMA = """
CREATE TABLE IF NOT EXISTS smtp_results (
 email TEXT PRIMARY KEY, result TEXT NOT NULL, checked_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS smtp_attempts (
 id INTEGER PRIMARY KEY, domain TEXT NOT NULL, at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS smtp_attempts_domain ON smtp_attempts(domain,at);
CREATE TABLE IF NOT EXISTS imported_identities (
 id INTEGER PRIMARY KEY, profile TEXT NOT NULL, employer TEXT NOT NULL, full_name TEXT NOT NULL,
 UNIQUE(profile,employer));
CREATE TABLE IF NOT EXISTS discovery_misses (
 request_key TEXT PRIMARY KEY, evidence_version INTEGER NOT NULL, result TEXT NOT NULL,
 checked_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS address_evidence (
 id INTEGER PRIMARY KEY, profile TEXT NOT NULL, employer TEXT NOT NULL, email TEXT NOT NULL,
 status TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS address_evidence_lookup ON address_evidence(profile, employer, email);
CREATE TABLE IF NOT EXISTS companies (
 id INTEGER PRIMARY KEY, company_name TEXT NOT NULL, website TEXT,
 email_domain TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(company_name, email_domain));
CREATE TABLE IF NOT EXISTS contacts (
 id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, linkedin_url TEXT UNIQUE NOT NULL,
 company_id INTEGER REFERENCES companies(id), job_title TEXT, source_url TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS email_patterns (
 id INTEGER PRIMARY KEY, company_id INTEGER REFERENCES companies(id) ON DELETE CASCADE,
 pattern TEXT, supporting_examples TEXT, source_urls TEXT, confidence_status TEXT,
 last_checked TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(company_id, pattern));
CREATE TABLE IF NOT EXISTS contact_emails (
 id INTEGER PRIMARY KEY, contact_id INTEGER REFERENCES contacts(id) ON DELETE CASCADE,
 email TEXT, confidence_status TEXT, source_url TEXT, supporting_evidence TEXT,
 syntax_valid BOOLEAN, domain_valid BOOLEAN, mx_valid BOOLEAN,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, last_checked TEXT DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(contact_id, email));
CREATE TABLE IF NOT EXISTS search_history (
 id INTEGER PRIMARY KEY, contact_id INTEGER REFERENCES contacts(id) ON DELETE CASCADE,
 search_timestamp TEXT DEFAULT CURRENT_TIMESTAMP, result_status TEXT,
 cache_hit BOOLEAN, error_message TEXT);
"""


@contextmanager
def connect(path=None):
    path = path or DB
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    try:
        with db:
            yield db
    finally:
        db.close()
