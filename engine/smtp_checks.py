"""Optional bounded SMTP envelope checks with local caching and rate limits."""
from datetime import datetime, timezone
import ipaddress
import json
import re
import secrets
import smtplib
import socket
import ssl
import time

import certifi
import dns.resolver

from database import connect
from evidence import valid_work_email
from mail_checks import syntax


def outcome(status, detail, **fields):
    return dict(status=status, detail=detail,
                checked=datetime.now(timezone.utc).isoformat(), log=[], **fields)


def reply_kind(code, message):
    message = message.decode("utf-8", "replace") if isinstance(message, bytes) else str(message)
    if code == 250:
        return "ACCEPTED"
    if code == 550 and re.search(r"\b5\.1\.1\b|no such user|user unknown|recipient not found", message, re.I):
        return "REJECTED"
    return "INCONCLUSIVE"


class BoundedSMTP(smtplib.SMTP):
    def __init__(self, host, address, family, deadline):
        self.address, self.family, self.deadline = address, family, deadline
        super().__init__(local_hostname=socket.getfqdn(), timeout=self.remaining())
        self._host = host
        try:
            self.connect(host, 25)
        except OSError:
            self.close()
            raise

    def remaining(self):
        value = self.deadline - time.monotonic()
        if value <= 0:
            raise TimeoutError("SMTP lookup deadline reached")
        return min(value, 4)

    def _get_socket(self, host, port, timeout):
        connection = socket.socket(self.family, socket.SOCK_STREAM)
        try:
            connection.settimeout(self.remaining())
            connection.connect((self.address, 25))
            return connection
        except OSError:
            connection.close()
            raise

    def getreply(self):
        # Bound multiline replies and update the deadline on each received line.
        if self.file is None:
            self.file = self.sock.makefile("rb")
        lines = []
        for _ in range(32):
            self.sock.settimeout(self.remaining())
            line = self.file.readline(1025)
            if not line or len(line) > 1024:
                raise smtplib.SMTPServerDisconnected("Missing or oversized SMTP reply")
            if len(line) < 4 or not line[:3].isdigit():
                raise smtplib.SMTPResponseException(-1, b"Malformed SMTP reply")
            code = int(line[:3])
            lines.append(line[4:].strip())
            if line[3:4] != b"-":
                return code, b"\n".join(lines)
        raise smtplib.SMTPServerDisconnected("Too many SMTP reply lines")


def destinations(domain, deadline):
    resolver = dns.resolver.Resolver()
    resolver.lifetime = min(3, max(0.1, deadline - time.monotonic()))
    records = sorted(resolver.resolve(domain, "MX"), key=lambda row: row.preference)
    hosts = list(dict.fromkeys(str(row.exchange).rstrip(".") for row in records))
    if not hosts or "" in hosts:
        raise ValueError("Null MX or missing MX")
    found = False
    for host in hosts[:5]:
        addresses = []
        for kind, family in (("A", socket.AF_INET), ("AAAA", socket.AF_INET6)):
            if time.monotonic() >= deadline:
                return
            resolver.lifetime = min(3, max(0.1, deadline - time.monotonic()))
            try:
                addresses.extend((str(row), family) for row in resolver.resolve(host, kind))
            except dns.exception.DNSException:
                continue
        # Never connect to private or mixed public/private MX destinations.
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip, _ in addresses):
            continue
        for address, family in addresses[:4]:
            found = True
            yield host, address, family
    if not found:
        raise ValueError("MX destination is unavailable or resolves to a non-public address")


def destination(domain, deadline):
    return next(destinations(domain, deadline))


def probe(email, sender, resolve=None, factory=BoundedSMTP):
    """Fail over transport failures within one deadline; never submit DATA."""
    deadline = time.monotonic() + 15
    result = outcome("INCONCLUSIVE", "SMTP check did not complete")
    try:
        targets = [resolve(email.rsplit("@", 1)[1], deadline)] if resolve else destinations(email.rsplit("@", 1)[1], deadline)
        for target in targets:
            if time.monotonic() >= deadline:
                break
            result = _probe(email, sender, lambda *_: target, factory, deadline)
            # An SMTP reply (including policy/greylisting) is not a transport
            # failure. Do not evade it by probing more hosts.
            if result["detail"] != "SMTP connection, DNS or TLS check was blocked or unavailable":
                break
    except (OSError, ValueError, dns.exception.DNSException):
        result["detail"] = "SMTP connection, DNS or TLS check was blocked or unavailable"
    return result


def _probe(email, sender, resolve, factory, deadline):
    """Check one candidate and at most one random recipient on one MX."""
    result = outcome("INCONCLUSIVE", "SMTP check did not complete")
    smtp = None
    host = email.rsplit("@", 1)[1]
    try:
        mx, address, family = resolve(host, deadline)
        result["mx_host"] = mx
        smtp = factory(mx, address, family, deadline)
        code, message = smtp.ehlo()
        result["log"].append({"stage": "EHLO", "code": code})
        if code != 250:
            result["detail"] = "Server declined EHLO"
            return result
        if smtp.has_extn("starttls"):
            smtp.starttls(context=ssl.create_default_context(cafile=certifi.where()))
            code, _ = smtp.ehlo()
            result["log"].append({"stage": "EHLO_TLS", "code": code})
            if code != 250:
                result["detail"] = "Server declined EHLO after TLS"
                return result
        code, _ = smtp.mail(sender)
        result["log"].append({"stage": "MAIL_FROM", "code": code})
        if code != 250:
            result["detail"] = "Server declined envelope sender"
            return result
        code, message = smtp.rcpt(email)
        kind = reply_kind(code, message)
        result["log"].append({"stage": "RECIPIENT", "code": code})
        if kind == "REJECTED":
            result.update(status="REJECTED", detail="Server explicitly reported an unknown recipient")
            return result
        if kind != "ACCEPTED":
            result["detail"] = "Recipient response was temporary, policy-related or inconclusive"
            return result
        code, _ = smtp.rset()
        result["log"].append({"stage": "RESET", "code": code})
        if code != 250:
            result["detail"] = "Recipient accepted, but catch-all check could not start"
            return result
        code, _ = smtp.mail(sender)
        if code != 250:
            result["detail"] = "Recipient accepted, but control envelope was declined"
            return result
        control = "leadfinder-check-" + secrets.token_hex(12) + "@" + host
        code, message = smtp.rcpt(control)
        result["log"].append({"stage": "CONTROL_RECIPIENT", "code": code})
        kind = reply_kind(code, message)
        if kind == "ACCEPTED":
            result.update(status="CATCH_ALL", detail="Server accepted the candidate and a random recipient")
        elif kind == "REJECTED":
            result.update(status="ACCEPTED", detail="Server accepted the candidate and rejected a random recipient")
        else:
            result["detail"] = "Candidate accepted. Catch-all status remains inconclusive"
    except (OSError, ValueError, dns.exception.DNSException):
        result["detail"] = "SMTP connection, DNS or TLS check was blocked or unavailable"
    finally:
        if smtp is not None:
            # Closing discards the envelope without submitting message content.
            smtp.close()
    return result


def check(email, sender="", path=None):
    email, sender = valid_work_email(email), syntax(sender)
    if not email:
        return outcome("INVALID", "Enter a named professional email address")
    if not sender:
        return outcome("DISABLED", "Configure a work address you control as the envelope sender")
    host = email.rsplit("@", 1)[1]
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT result,checked_at FROM smtp_results WHERE email=?", (email,)).fetchone()
        if previous:
            result = json.loads(previous["result"])
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(previous["checked_at"]).replace(tzinfo=timezone.utc)).total_seconds()
            lifetime = 3600 if result["status"] == "INCONCLUSIVE" else 7 * 86400
            if age < lifetime:
                return dict(result, cache_hit=True)
        daily = db.execute("""SELECT count(*),max(at) FROM smtp_attempts
            WHERE domain=? AND at>=datetime('now','-1 day')""", (host,)).fetchone()
        if daily[0] >= 20:
            return outcome("RATE_LIMITED", "Domain reached the local daily lookup limit")
        if daily[1]:
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(daily[1]).replace(tzinfo=timezone.utc)).total_seconds()
            if elapsed < 60:
                return outcome("RATE_LIMITED", "Wait one minute between lookups for this domain")
        # Reserve before networking so concurrent processes share the limit.
        db.execute("INSERT INTO smtp_attempts(domain) VALUES(?)", (host,))
    result = probe(email, sender)
    with connect(path) as db:
        db.execute("""INSERT INTO smtp_results(email,result) VALUES(?,?)
            ON CONFLICT(email) DO UPDATE SET result=excluded.result,checked_at=CURRENT_TIMESTAMP""",
            (email, json.dumps(result)))
    return result


def attach(result, sender="", path=None, max_checks=2):
    """Annotate one best candidate without changing identity evidence."""
    if not result.get("email") or result["status"] in {"INVALID", "NOT_FOUND"}:
        return result
    if max_checks < 1:
        return result
    details = check(result["email"], sender, path)
    result = dict(result, smtp=details, mailbox_verification=details["status"],
                  delivery_status=details["detail"])
    risk = {"CATCH_ALL": "catch_all", "INCONCLUSIVE": "inconclusive",
            "ACCEPTED": "accepted", "REJECTED": "rejected"}.get(details["status"], "not_checked")
    result.update(delivery_risk=risk, risky=risk != "accepted")
    if risk == "accepted" and "smtp_delivery" in result.get("review_reasons", []):
        result["review_reasons"] = [r for r in result["review_reasons"] if r != "smtp_delivery"]
        result["review_required"] = bool(result["review_reasons"])
    if risk in {"catch_all", "inconclusive"}:
        result["review_required"] = True
        result["review_reasons"] = sorted(set(result.get("review_reasons", []) + ["smtp_delivery"]))
        order = {"VERIFIED": 0, "PUBLICLY_DOCUMENTED": 1, "INFERRED": 2}
        alternatives = list(result.get("alternatives", []))
        stronger = [x for x in alternatives if x.get("email") != result["email"]
                    and order.get(x.get("status"), 9) < order.get(result["status"], 9)
                    and x.get("smtp", {}).get("status") != "REJECTED"]
        if stronger:
            best = min(stronger, key=lambda x: order[x["status"]])
            previous = {key: result.get(key) for key in ("email", "status", "source", "evidence", "method")}
            previous.update(smtp=details, delivery_risk=risk, risky=True)
            alternatives.remove(best)
            for key in ("email", "status", "source", "evidence", "method"):
                result[key] = best.get(key, "")
            result.pop("smtp", None)
            result.update(alternatives=alternatives + [previous], delivery_risk="not_checked", risky=True,
                          mailbox_verification="Untested fallback", delivery_status="Stronger-source mailbox acceptance untested",
                          message="Selected stronger identity evidence; previous candidate has uncertain SMTP delivery.")
    if details["status"] == "REJECTED":
        rejected = {key: result.get(key) for key in ("email", "status", "source", "evidence", "method")}
        rejected["smtp"] = details
        alternatives = list(result.get("alternatives", []))
        best = next((x for x in alternatives if x.get("email") != rejected["email"]
                     and x.get("status") in {"VERIFIED", "PUBLICLY_DOCUMENTED", "INFERRED"}
                     and x.get("smtp", {}).get("status") != "REJECTED"), None)
        if best:
            alternatives.remove(best)
            for key in ("email", "status", "source", "evidence", "method"):
                result[key] = best.get(key, "")
            result.pop("smtp", None)
            result.update(mailbox_verification="Untested fallback", delivery_status="Fallback mailbox acceptance untested",
                          delivery_risk="not_checked", risky=True, review_required=True,
                          message="First candidate rejected; selected the next unverified candidate.")
        else:
            result.update(email=None, status="INVALID", message="SMTP server rejected this recipient")
        result["alternatives"] = alternatives + [rejected]
        if best and max_checks > 1:
            # check() applies the same cache and shared domain limits. A rate
            # limit remains explicit; never bypass it to probe the fallback.
            result["review_reasons"] = result.get("review_reasons", []) + ["smtp_delivery"]
            return attach(result, sender, path, max_checks=max_checks - 1)
    return result

