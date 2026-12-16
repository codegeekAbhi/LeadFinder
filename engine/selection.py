"""Select only a uniquely highest-priority candidate, never break evidence ties."""


def choose_primary(candidates, domain='', include_inferred=False):
    priority = {'VERIFIED': 0, 'PUBLICLY_DOCUMENTED': 1}
    if include_inferred:
        priority['INFERRED'] = 2
    eligible = [item for item in candidates if item.get('email')
                and item.get('status') in priority
                and item.get('smtp', {}).get('status') != 'REJECTED']
    if not eligible:
        return None
    def score(item):
        return priority[item['status']], item['email'].rsplit('@', 1)[-1].lower() != domain.lower()
    best_score = min(map(score, eligible))
    best = {item['email'].lower(): item for item in eligible if score(item) == best_score}
    return next(iter(best.values())) if len(best) == 1 else None
