import re
import unicodedata

PATTERNS = {
    "first": "{first}", "last": "{last}", "first.last": "{first}.{last}",
    "firstlast": "{first}{last}", "flast": "{initial}{last}",
    "first_last": "{first}_{last}", "first.l": "{first}.{last_initial}",
    "f.last": "{initial}.{last}", "first-last": "{first}-{last}",
    "f_last": "{initial}_{last}", "fm.last": "{initial}{middle_initial}.{last}",
    "first.m.last": "{first}.{middle_initial}.{last}",
    "f.l": "{initial}.{last_initial}", "fl": "{initial}{last_initial}",
    "firstl": "{first}{last_initial}",
}


def normalize(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in value if not unicodedata.combining(c))


def name_parts(name):
    cleaned = normalize(name.strip())
    cleaned = re.sub(r"[,].*$", "", cleaned)
    words = re.findall(r"[^\W_]+(?:[-'’][^\W_]+)*", cleaned, re.UNICODE)
    while words and words[0] in {"dr", "mr", "mrs", "ms", "prof"}:
        words.pop(0)
    while words and words[-1] in {"jr", "sr", "ii", "iii", "phd", "md"}:
        words.pop()
    return words


def variants(name, pattern):
    parts = name_parts(name)
    if len(parts) < 2:
        return []
    clean = lambda value: re.sub(r"[^a-z0-9]", "", value)
    first = clean(parts[0])
    middle = clean(parts[1]) if len(parts) > 2 else ""
    if pattern in {"fm.last", "first.m.last"} and not middle:
        return []
    surnames = [parts[-1]]
    if len(parts) > 2:
        surnames.append("".join(parts[1:]))
    if pattern in {"first.last", "firstlast"}:
        if '-' in parts[-1]:
            surnames.append(parts[-1])
        if len(parts) > 2:
            surnames.append("-".join(parts[1:]))
    if pattern in {"fm.last", "first.m.last"}:
        surnames = [parts[-1]]
    output = []
    for surname in surnames:
        last = clean(surname)
        if first and last:
            output.append(PATTERNS[pattern].format(first=first, last=last,
                          initial=first[0], last_initial=last[0], middle_initial=middle[:1]))
            if pattern in {"first.last", "firstlast"} and '-' in surname:
                hyphenated = re.sub(r"[^a-z0-9-]", "", surname)
                output.append(PATTERNS[pattern].format(first=first, last=hyphenated,
                              initial=first[0], last_initial=last[0], middle_initial=middle[:1]))
    return list(dict.fromkeys(output))


def detect(examples, domain):
    observed = {}
    for name, email, source in examples:
        local, _, host = email.lower().rpartition("@")
        if host != domain:
            continue
        for pattern in PATTERNS:
            if local in variants(name, pattern):
                observed.setdefault(pattern, []).append([name, email, source])
    def weight(item):
        support = item[1]
        people = len({normalize(n) for n, _, _ in support})
        sources = len({s for _, _, s in support if s.startswith(("https://", "http://"))})
        return (people >= 2 and sources >= 2, people, sources)
    return sorted(observed.items(), key=weight, reverse=True)

