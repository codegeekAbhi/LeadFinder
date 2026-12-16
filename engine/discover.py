"""LeadFinder v2 JSON interface for JobSearchAgent and local callers."""
import argparse
import json
from urllib.parse import urlsplit

from company_finder import linkedin
from email_finder import search, fresh, CONFIRMED, PUBLIC, STRONG, WEAK, INVALID
from mail_checks import routing
from evidence import current
from database import connect
from config import TTL
from selection import choose_primary


def discover(profile, company, name="", website="", sources=(), smtp=False, smtp_sender="", **options):
    result = discover_evidence(profile, company, name, website, sources, **options)
    if smtp:
        from smtp_checks import attach
        return attach(result, smtp_sender, options.get("path"))
    return result


def discover_evidence(profile, company, name="", website="", sources=(), employer_override=None, **options):
    profile = linkedin(profile)
    if not company.strip():
        raise ValueError("Current company is required.")
    with connect(options.get("path")) as db:
        known = db.execute("SELECT full_name,result,updated_at FROM contacts WHERE linkedin_url=?",
                           (profile,)).fetchone()
        feedback = current(db, profile, company)
    name = name or (known["full_name"] if known else "")
    confirmed = [row for row in feedback if row["status"] == CONFIRMED
                 and fresh(row["created_at"], TTL["employment"])]
    if (len(confirmed) == 1 and fresh(confirmed[0]["created_at"], TTL["employment"])
            and not options.get("refresh") and not sources):
        address = confirmed[0]["email"]
        host = address.rsplit("@", 1)[1]
        valid, mx, detail = options.get("dns_check", routing)(host)
        status = "INVALID" if valid is False or mx is False else "VERIFIED"
        return {"profile": profile, "name": name, "company": company, "status": status,
                **verified_fields(confirmed[0]), "email": address if status != "INVALID" else None,
                "domain": host, "routing": detail,
                "mailbox_verification": "Recorded confirmation",
                "delivery_status": "Domain routing checked. Current mailbox delivery untested",
                "delivery_risk": "not_checked", "risky": True}
    if not name:
        return empty(profile, name, company, "Full name is needed for public discovery.")
    result = search(name, profile, company=company, website=website, sources=sources, **options)
    output = empty(profile, name, company, result.get("message", ""))
    output.update(checked=result["checked"], domain=result["domain"],
                  sources=result["sources"], errors=result["errors"],
                  cache_hit=result.get("cache", False), routing=result["routing"])
    if any(error.startswith("Employer conflict:") for error in result["errors"]):
        override = bool(company and (website or options.get("email_domain"))) if employer_override is None else employer_override
        output["employer_conflict"] = True
        output["warnings"] = ["Public employer evidence conflicts with the requested company."]
        if not override:
            output.update(review_required=True, review_reasons=["employer_conflict"], identity_review_required=True)
        output["message"] = "Continuing for the explicitly requested employer and domain." if override else "Public employer evidence conflicts with the requested company; review before using an address."
    if result["status"] == INVALID:
        output["status"] = "INVALID"
        return output
    for candidate in result["candidates"]:
        status = candidate["status"]
        source = candidate["source"]
        host = urlsplit(source).hostname or ""
        # Public auto-drafting requires first-party attribution on the official
        # website or documented mail domain.
        domains = {result["domain"], urlsplit(result["website"]).hostname or ""}
        domains.discard("")
        if status == CONFIRMED and confirmed and any(
            row["email"] == candidate["email"] for row in confirmed
        ):
            category, method = "VERIFIED", "Recorded confirmation"
        elif status == PUBLIC and any(host == d or host.endswith("." + d) for d in domains):
            category, method = "PUBLICLY_DOCUMENTED", "Named address on employer website"
        elif status in (STRONG, WEAK):
            category, method = "INFERRED", "Observed company pattern"
        else:
            category, method = "NOT_FOUND", status
        output["alternatives"].append({**candidate, "status": category, "method": method})
    output.update(mailbox_verification="No live mailbox verification",
                  delivery_status="Domain routing checked. Mailbox acceptance untested")
    published = [x for x in output["alternatives"]
                 if x["status"] in {"VERIFIED", "PUBLICLY_DOCUMENTED"}]
    best = choose_primary(published, result["domain"])
    if len(published) > 1:
        if best:
            output["message"] = "Selected the uniquely highest-priority supported address; additional published addresses are retained."
        else:
            output.update(review_required=True, identity_review_required=True)
            output["review_reasons"] = output.get("review_reasons", []) + ["published_ambiguity"]
            output["message"] = "Multiple equally supported addresses need review."
    best = best or (None if published else next((x for x in output["alternatives"] if x["status"] == "INFERRED"), None))
    if best:
        output.update(status=best["status"], email=best["email"], evidence=best["evidence"],
                      source=best["source"], method=best["method"])
        output["alternatives"].remove(best)
    return output


def verified_fields(row):
    return {"email": row["email"], "evidence": row["source"], "source": row["source"],
            "method": "Recorded confirmation", "checked": row["created_at"],
            "cache_hit": True, "alternatives": [], "errors": []}


def empty(profile, name, company, message):
    from datetime import datetime, timezone
    return dict(profile=profile, name=name, company=company, status="NOT_FOUND", email=None,
                evidence="", source="", method="", checked=datetime.now(timezone.utc).isoformat(),
                alternatives=[], message=message, cache_hit=False, errors=[],
                mailbox_verification="Unavailable", delivery_status="Unknown",
                delivery_risk="not_checked", risky=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linkedin", required=True)
    parser.add_argument("--company", required=True)
    parser.add_argument("--name", default="")
    parser.add_argument("--website", default="")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--smtp", action="store_true", help="Check the best candidate via SMTP")
    parser.add_argument("--smtp-sender", default="", help="Work address you control for the envelope sender")
    args = parser.parse_args()
    print(json.dumps(discover(args.linkedin, args.company, args.name, args.website, args.source,
                              refresh=args.refresh, smtp=args.smtp, smtp_sender=args.smtp_sender), ensure_ascii=False))

