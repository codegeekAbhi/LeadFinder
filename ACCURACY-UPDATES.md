# Accuracy updates (2.1.3)


- Discovery includes `delivery_risk` (`not_checked`, `accepted`, `catch_all`, `inconclusive`, or `rejected`) and `risky`. These describe delivery evidence only; `status` continues to describe identity evidence. SMTP acceptance does not confirm ownership. `review_required` flags ambiguity, conflicting employer evidence, and uncertain SMTP outcomes.
- Explicit employers take precedence over conflicting public employment metadata. Old-employer research URLs are not reused for a new employer. Existing cache results are recomputed for this pipeline revision.
- Title/meta context is evidence, not confirmation. When no domain or website is supplied, the configured `LEADFINDER_SEARCH_URL` endpoint can research official root websites. The page title must support the company name; ambiguous matches require a supplied website. A website domain is still not proof of a particular employee mailbox.
- Observed patterns outrank guesses. Leading forms share candidate slots before additional surname variants. A middle name is no longer used as a standalone surname; middle-initial formats remain supported.
- SMTP checking remains opt-in. No live network checks or Gmail changes were made while testing these updates.
