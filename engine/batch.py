"""Local match, deduplicate and enrich up to 40 rows for JobSearchAgent."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3

from company_finder import linkedin
from config import TTL
from database import connect
from discover import discover
from email_finder import fresh
from matching import company_key, match, person_key


def fingerprint(db):
    # Local evidence and contact changes invalidate previously unsuccessful requests.
    return tuple(db.execute("""SELECT (SELECT coalesce(max(id),0) FROM address_evidence),
        (SELECT coalesce(max(updated_at),'') FROM contacts),
        (SELECT count(*) FROM imported_identities),
        (SELECT coalesce(max(last_checked),'') FROM email_patterns)""").fetchone())


def enrich_one(row, path=None, refresh=False, **options):
    if not isinstance(row, dict):
        return {"status": "INVALID", "reason": "expected_object"}
    for field in ("email", "linkedin_url", "name", "full_name", "company", "website"):
        if field in row and not isinstance(row[field], str):
            return {"status": "INVALID", "reason": "invalid_field_type", "field": field}
    email = row.get("email", "").strip()
    profile = row.get("linkedin_url", "").strip()
    name = row.get("full_name", row.get("name", "")).strip()
    company = row.get("company", "").strip()
    resolution = match(email=email, profile=profile, name=name, company=company, path=path)
    if email or not profile or resolution["status"] in {"INVALID", "AMBIGUOUS"}:
        if resolution["status"] != "MATCHED":
            return {"status": "NOT_FOUND" if resolution["status"] == "UNMATCHED" else resolution["status"],
                    "match": resolution}
    if resolution["status"] == "MATCHED":
        name = name or resolution["name"]
        company = resolution["company"]
        profile = resolution["profile"]
    try:
        profile = linkedin(profile)
    except ValueError:
        return {"status": "INVALID", "reason": "invalid_linkedin_url"}
    if not company:
        return {"status": "NOT_FOUND", "reason": "current_company_required", "profile": profile}
    sources = row.get("sources", [])
    if not isinstance(sources, list) or any(not isinstance(s, str) for s in sources):
        return {"status": "INVALID", "reason": "sources_must_be_url_list"}
    key = hashlib.sha256(json.dumps([profile, person_key(name), company_key(company),
                                    row.get("website", ""), sources], sort_keys=True).encode()).hexdigest()
    with connect(path) as db:
        version = json.dumps(fingerprint(db))
        prior = db.execute("SELECT * FROM discovery_misses WHERE request_key=?", (key,)).fetchone()
        if (prior and not refresh and not options and prior["evidence_version"] == version
                and fresh(prior["checked_at"], 1)):
            return dict(json.loads(prior["result"]), cache_hit=True)
    result = discover(profile, company, name, website=row.get("website", ""),
                      sources=sources, path=path, refresh=refresh, **options)
    result["match"] = resolution
    # Cache genuine evidence misses for a day. Transient source failures remain retryable.
    if result["status"] == "NOT_FOUND" and not result.get("errors") and not options:
        with connect(path) as db:
            db.execute("""INSERT INTO discovery_misses(request_key,evidence_version,result) VALUES(?,?,?)
                ON CONFLICT(request_key) DO UPDATE SET evidence_version=excluded.evidence_version,
                result=excluded.result,checked_at=CURRENT_TIMESTAMP""",
                (key, json.dumps(fingerprint(db)), json.dumps(result)))
    return result


def enrich_batch(rows, path=None, refresh=False, **options):
    if not isinstance(rows, list) or len(rows) > 40:
        raise ValueError("Provide a JSON array of at most 40 contacts.")
    results, seen = [], {}
    for index, row in enumerate(rows, 1):
        # Only identical requests deduplicate. Employer and research inputs are part of the key.
        key = json.dumps(row, sort_keys=True)
        if key in seen:
            result = deepcopy(results[seen[key] - 1])
            result.update(row=index, duplicate_of=seen[key], cache_hit=True)
        else:
            try:
                result = enrich_one(row, path=path, refresh=refresh, **options)
            except (ValueError, OSError, sqlite3.Error) as error:
                result = {"status": "ERROR", "reason": str(error)}
            seen[key] = index
            result["row"] = index
        results.append(result)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--smtp", action="store_true")
    parser.add_argument("--smtp-sender", default="")
    args = parser.parse_args()
    options = {"smtp": True, "smtp_sender": args.smtp_sender} if args.smtp else {}
    print(json.dumps(enrich_batch(json.loads(args.file.read_text()), refresh=args.refresh, **options), ensure_ascii=False))
