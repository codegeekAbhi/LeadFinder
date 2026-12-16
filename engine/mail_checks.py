import dns.resolver
from email_validator import EmailNotValidError, validate_email


def syntax(email):
    try:
        return validate_email(email, check_deliverability=False,
                              allow_smtputf8=False).normalized
    except EmailNotValidError:
        return None


def routing(domain, resolver=None):
    resolver = resolver or dns.resolver.Resolver()
    resolver.lifetime = 3
    try:
        records = resolver.resolve(domain, "MX")
        if any(str(record.exchange) != "." for record in records):
            return True, True, "MX records found"
        return True, False, "Null MX. Domain declines email"
    except dns.resolver.NXDOMAIN:
        return False, False, "Domain does not exist"
    except dns.resolver.NoAnswer:
        unknown = False
        for kind in ("A", "AAAA"):
            try:
                if resolver.resolve(domain, kind):
                    return True, None, "No MX. Address record allows SMTP fallback"
            except dns.resolver.NoAnswer:
                pass
            except dns.exception.DNSException:
                unknown = True
        return (True, None, "DNS lookup inconclusive") if unknown else (
            True, False, "No MX or address records")
    except dns.exception.DNSException:
        return None, None, "DNS lookup inconclusive"
