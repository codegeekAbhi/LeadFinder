# LeadFinder

**Use the tool:** [https://codegeekAbhi.github.io/LeadFinder/](https://codegeekAbhi.github.io/LeadFinder/)

A free work-email research app with a GitHub Pages interface, a local Python research engine, and a reusable local MCP plugin. All generated addresses retain explicit evidence and delivery labels. No messages are sent.

## Publish the website on GitHub Pages

1. Push this entire folder to your `LeadFinder` repository, preserving subfolders and hidden files.
2. Open the repository **Settings → Pages**.
3. Under **Build and deployment**, select **Deploy from a branch**.
4. Choose **main** and **/docs**, then **Save**.
5. Once GitHub finishes deployment, open `https://codegeekAbhi.github.io/LeadFinder/`.

For free GitHub Pages hosting, use a public repository. GitHub documents plan availability and setup at https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site . The distribution includes no personal contacts, tokens, Gmail records, or private database. Keep those out of your public repository.

## What works on GitHub Pages alone

- Single-person and bulk CSV candidate generation (up to 40 contacts).
- Pattern inference from name/email examples you supply, scoped to the exact domain.
- Common-format fallback guesses when no observed pattern exists.
- Copy addresses, export CSV, and open public Google research queries.
- Responsive dashboard without API keys, a paid plan, or a build step.

Browser mode uses a name plus an entered company domain. It does **not** scrape LinkedIn, run automatic Google searches, verify a mailbox, perform SMTP checks, read Gmail, or access a commercial contact database. A LinkedIn URL alone cannot reveal a hidden email. Company examples and connection tokens stay in the current tab's memory and clear on reload; lookups are not stored by this interface. Clicking a Google research link sends that query to Google.

## Use the full local research engine for free

GitHub Pages serves static HTML/CSS/JavaScript and cannot execute the Python engine or SMTP networking. To use public-page research, your own contact evidence, pattern detection, and DNS routing checks:

```sh
sh setup.sh
sh Start-Web.command
```

The command prints a localhost URL and a temporary access token. Open that localhost URL, choose **Research settings**, enter the URL/token, and click **Connect engine**. Return to **Find an email** and provide a full name, current company, company domain, and LinkedIn profile URL. Add public biography/team URLs for better evidence. The local interface uses the same files as the GitHub Pages website.

The default local API listens on `127.0.0.1:8765`, requires the temporary token, and accepts only the local interface's origins. The SQLite evidence store is created at `~/.local/share/leadfinder/leadfinder.db`. Each person running the package has their own store. No SMTP probing is exposed by this web API; the existing opt-in CLI/MCP tool can perform it with a sender address you control.

To try connecting your hosted Pages interface to the local engine, run:

```sh
sh Start-Web.command --origin https://YOUR-USERNAME.github.io
```

Allow only your exact Pages origin, without `/LeadFinder/`. Browsers may restrict HTTPS pages from contacting localhost; local-network access policies vary. If connection is blocked, open the localhost interface instead. Keeping your Mac/service running is necessary for live research; GitHub Pages alone cannot replace it. Do not expose this loopback server directly to the internet. A hosted backend would require separate hosting, HTTPS, authentication, and usage controls; this package does not promise a free always-on hosted backend.

Automatic web search in the Python engine requires an authorized SearXNG JSON endpoint set in `LEADFINDER_SEARCH_URL`. Without it, use direct public source URLs and your own examples. No search endpoint, provider account, or API credential is included.

## CSV formats

Bulk contacts:

```csv
name,company,domain,linkedin_url
Alex Morgan,Acme,acme.com,https://www.linkedin.com/in/alex-morgan/
```

Company examples (Research settings):

```csv
name,email
Jamie Rivera,jamie.rivera@acme.com
```

These examples are fictional. Supply your own reliable evidence. Browser examples are used only in browser mode; the local engine uses its own database/public evidence. The existing local dashboard supports importing name/profile/company/email evidence.

## Evidence and delivery labels

- `VERIFIED`: a recorded direct confirmation, not a fresh delivery guarantee.
- `PUBLICLY_DOCUMENTED`: named employer-page evidence.
- `INFERRED`: an observed email format; ownership is unconfirmed.
- `UNVERIFIED_GUESS`: a common-format candidate without sufficient supporting evidence.
- `NOT_FOUND` / `INVALID`: insufficient evidence / unsuitable address or domain.

Delivery risk is separate from identity evidence. `not_checked`, `catch_all`, and `inconclusive` do not establish deliverability. SMTP `accepted` still does not identify the mailbox owner. See `ACCURACY-UPDATES.md` for engine details.

## Existing Python dashboard and MCP plugin

`sh Start-LeadFinder.command` opens the existing Streamlit dashboard at `http://localhost:8502`. The `skills/`, `scripts/`, `plugin.json`, `.codex-plugin/`, and MCP manifests preserve the local plugin distribution. Run `setup.sh` before installing the local plugin in a supported desktop client. Cloud clients need a separately accessible service connection; uploading a ZIP does not host your Mac's process.

## Tests

Run from the repository root after `setup.sh` (Python 3.9+; Node 18+ for browser-core tests):

```sh
(cd engine && "$HOME/.local/share/leadfinder/runtime/bin/python" -B -m unittest discover -s tests)
"$HOME/.local/share/leadfinder/runtime/bin/python" -B -m unittest discover -s tests
node --test tests/core.test.mjs
```

All network behavior in automated tests uses mocks. There are no paid APIs or required subscriptions. Initial setup downloads open-source dependencies. Public sources may block automated access, and commercial-database coverage is not provided.
