---
name: find-work-email
description: Find evidence-supported professional work emails from LinkedIn profile URLs using local LeadFinder. Use for named recipients, cold outreach research, address checks, and explicit email corrections. Supports up to 40 contacts.
---

Use `find_work_emails` with a contacts array. A contact can contain only `linkedin_url`; full_name, company, website and public sources are optional hints. Do not require the user to provide all of them up front.

Start with the exact profile and use available context. If LeadFinder returns NEEDS_DETAILS, use this chat's public search tools to establish the exact person's name and current employer, then retry with credible sources and the missing hints. Never infer an identity from a profile slug. Skip restricted pages and access challenges. Ask the user only for details that available research cannot establish. An explicit email identifier that misses stays a miss; do not substitute another person.

Report the address, evidence category, source and check date. By default the URL-first tool returns supported addresses or a clear miss. Set include_inferred=true only when the user requests inferred candidates; they remain INFERRED, risky, and require recipient review. Bare common-format guesses remain withheld. VERIFIED means a recorded direct/user confirmation, not independently guaranteed delivery. PUBLICLY_DOCUMENTED means a named employer-page address. Do not describe pattern inference, provider data, DNS routing, or SMTP acceptance alone as confirmed ownership. Respect employer conflicts, stale records, suppression feedback and review_required.

When the user explicitly supplies a correct address for a known person, save it with `record_work_email`, the exact LinkedIn profile, current employer, full name and a source noting user confirmation. Use Previously confirmed for that explicit correction; use Provider supplied for unconfirmed provider data. Record Bounced, Wrong person, or Previous employer when the user reports those outcomes. Do not save suggestions as confirmed. Contact evidence belongs in the private database, never in the public repository or portable plugin files.

For cold outreach, research and prepare recipient details. Create or update Gmail drafts only when requested, preserve their contents, attachments and signature references, and handle duplicates. Filling guessed addresses requires explicit user authorization; observed-pattern candidates require include_inferred=true and must stay labeled INFERRED. Sending requires an explicit instruction to send; a lookup request does not authorize sending.

Use `check_work_email` only when SMTP checking is requested or opted into, with a sender the user controls. It performs bounded MX failover for transport failures, checks at most one candidate and one random control after a working connection, and submits no DATA. Preserve identity confidence and distinguish ACCEPTED, CATCH_ALL, REJECTED and INCONCLUSIVE as server behavior.

Local installation: ~/.codex/leadfinder/plugin. The runtime and private database remain in ~/.local/share/leadfinder/runtime and ~/.local/share/leadfinder/leadfinder.db. They persist outside Downloads and the plugin cache. Public profile research needs an authorized LEADFINDER_SEARCH_URL endpoint, or public research supplied by this chat; no commercial contact database or hosted research service is bundled.

If MCP tools are unavailable but local execution is available, run ~/.local/share/leadfinder/runtime/bin/python -B ~/.codex/leadfinder/plugin/engine/internal_pipeline.py CONTACTS.json, where the file contains a contact array. For explicit feedback, pass --record FEEDBACK.json instead, with the record_work_email fields. Keep transient input/output files in a temporary directory. Local access does not make this service available to cloud/web/mobile chats; those need a separately reachable connection. Use the installed plugin's README for setup.
