"""Evidence-only contact lookup and explicit feedback for local chats/MCP."""
import argparse
import csv
import io
import json
from pathlib import Path
import sqlite3

from company_finder import linkedin
from evidence import import_csv, record, STATUSES
from matching import match
from profile_lookup import lookup_profile


def find_contacts(contacts, path=None, refresh=False, **options):
    if not isinstance(contacts, list) or not 1 <= len(contacts) <= 40:
        raise ValueError('Provide between 1 and 40 contacts.')
    results = []
    for index, row in enumerate(contacts, 1):
        try:
            if not isinstance(row, dict):
                raise ValueError('Each contact must be an object.')
            for key in ('linkedin_url', 'full_name', 'name', 'company', 'website', 'email'):
                if not isinstance(row.get(key, ''), str):
                    raise ValueError('Contact fields must be strings.')
            profile = row.get('linkedin_url', '').strip()
            name = row.get('full_name', row.get('name', '')).strip()
            company = row.get('company', '').strip()
            resolution = None
            if row.get('email') or not profile:
                resolution = match(email=row.get('email', ''), profile=profile,
                                   name=name, company=company, path=path)
                if resolution['status'] != 'MATCHED':
                    results.append(dict(row=index, status='NOT_FOUND', email=None,
                                        reason=resolution['reason'], match=resolution))
                    continue
                profile = resolution['profile']
                name = name or resolution['name']
                company = company or resolution['company']
            sources = row.get('sources', [])
            if (not isinstance(sources, list) or len(sources) > 8
                    or any(not isinstance(source, str) for source in sources)):
                raise ValueError('Provide up to eight public source URLs.')
            result = lookup_profile(profile, name=name, company=company,
                                    website=row.get('website', ''), sources=sources,
                                    path=path, refresh=refresh, **options)
            result['row'] = index
            if resolution:
                result['match'] = resolution
            results.append(result)
        except (ValueError, OSError, sqlite3.Error) as error:
            results.append(dict(row=index, status='ERROR', email=None, reason=str(error)))
    return results


def record_contact(details, path=None):
    """Record user confirmation/provider feedback without publishing the record."""
    profile = linkedin(details['linkedin_url'])
    company, email = details['company'].strip(), details['email'].strip()
    status = details['status']
    if status not in STATUSES:
        raise ValueError('Unsupported evidence status.')
    source = details.get('source', '').strip()
    if not source:
        raise ValueError('Describe who supplied or confirmed the address.')
    # Validate all input before writing an identity record. record() validates
    # named work address, employer and status and preserves suppression history.
    from evidence import valid_work_email
    if not company or not valid_work_email(email):
        raise ValueError('Provide a company and named professional email.')
    name = details.get('full_name', '').strip()
    if name:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['linkedin_url', 'company', 'email', 'full_name', 'source'])
        writer.writerow([profile, company, email, name, source])
        import_csv(output.getvalue(), path)
    record(profile, company, email, status, source, path)
    return dict(status='SAVED', profile=profile, company=company, email=email.lower(),
                evidence_status=status, source=source, delivery_status='Mailbox delivery not independently tested')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path, help='JSON contact array, or feedback object with --record')
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--include-inferred', action='store_true', help='Opt into unverified observed-pattern candidates')
    parser.add_argument('--record', action='store_true')
    args = parser.parse_args()
    data = json.loads(args.file.read_text())
    result = record_contact(data) if args.record else find_contacts(data, refresh=args.refresh, include_inferred=args.include_inferred)
    print(json.dumps(result, ensure_ascii=False))
