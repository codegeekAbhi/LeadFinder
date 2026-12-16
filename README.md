# LeadFinder

**Use the tool:** [https://codegeekAbhi.github.io/LeadFinder/](https://codegeekAbhi.github.io/LeadFinder/)

A LinkedIn URL-first work-email research app with a GitHub Pages interface, a local Python research engine, and a reusable MCP plugin. The website returns supported email evidence or a clear miss; it does not present pattern guesses as found emails.

## Publish the website on GitHub Pages

1. Push this entire folder to your `LeadFinder` repository, preserving subfolders and hidden files.
2. Open the repository **Settings → Pages**.
3. Under **Build and deployment**, select **Deploy from a branch**.
4. Choose **main** and **/docs**, then **Save**.
5. Once GitHub finishes deployment, open `https://YOUR-USERNAME.github.io/LeadFinder/`.

For free GitHub Pages hosting, use a public repository. GitHub documents plan availability and setup at https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site . The distribution includes no personal contacts, tokens, Gmail records, or private database. Keep those out of your public repository.

## Find an email from a LinkedIn URL

The main form now asks for **one LinkedIn profile URL**. Bulk lookup accepts one profile URL per line, up to 40. Names, company domains, and biography URLs are no longer required up front.

The connected engine tries recent local identities, public search results for the **exact** LinkedIn URL, and public structured Person data linking that same profile to its employer. It then researches the company domain and named work-email evidence. It does not derive an identity from a URL slug. Conflicting employers, ambiguous names, stale imports, and unavailable evidence remain unresolved until clarified. Optional details appear behind a collapsed section and can be requested only when needed.

### Evidence-only results

The URL-first web API returns an email only for:

- `VERIFIED`: recently recorded direct confirmation, scoped to that profile and employer.
- `PUBLICLY_DOCUMENTED`: a named address attributed on an employer website.

Inferred formats, provider-supplied guesses, and SMTP acceptance alone do **not** become found emails. They are withheld from the main result and CSV. Multiple published addresses or conflicting evidence trigger review rather than choosing an address automatically. `NOT_FOUND` means no supported email was established; `NEEDS_DETAILS` identifies only the missing context. Public evidence may be stale and recorded confirmation is not a delivery guarantee. No tool can guarantee correct ownership or delivery for every LinkedIn URL.

## What the hosted website can do

GitHub Pages hosts this interface. It cannot execute Python, search restricted LinkedIn pages, access a contact database, or perform SMTP checks. The website needs a running research service and actual evidence to retrieve addresses. A static page alone cannot provide Mailmeteor-like database coverage. There is no embedded paid API, bundled contact database, hidden scraper, or cloud backend in this repository.

If no service is connected, the website explains the one-time setup; it does not substitute generated suggestions. Copy and CSV export work on supported research results. No messages are sent.

## Run the research service for free

```sh
sh setup.sh
sh Start-Web.command
```

The launcher opens the local website and connects it automatically using a temporary token in the URL fragment. The interface removes the fragment immediately and retains the token in tab memory. To avoid opening the browser automatically, add `--no-open`.

To resolve previously unknown profiles automatically, configure an authorized SearXNG JSON endpoint before starting the service:

```sh
export LEADFINDER_SEARCH_URL=https://YOUR-AUTHORIZED-SEARCH-ENDPOINT
sh Start-Web.command
```

An endpoint is not included, and its availability/cost depends on your provider. You may self-host SearXNG. Without a search endpoint, URL-only lookup can use recent contacts already in your own local evidence store, but cannot establish unknown profiles automatically. A missed lookup can accept optional name/company/website hints and direct public sources; adding hints does not make an inferred address confirmed.

The local service listens on `127.0.0.1:8765`, requires a temporary token, and uses `~/.local/share/leadfinder/leadfinder.db`. The web API does not expose SMTP probing. Existing opt-in CLI/MCP checks remain separate.

To try the hosted website with your local service:

```sh
sh Start-Web.command --origin https://codegeekAbhi.github.io
```

Open **Research settings** in the hosted interface and enter the service URL/token once per tab. The origin excludes `/LeadFinder/`. Some browsers block HTTPS-to-localhost connections; the automatically opened localhost interface avoids this issue. Your computer and local service must stay running. A remote backend would need separate hosting, authentication, HTTPS, and usage controls; none is provisioned by this repository.

## Bulk input

```text
https://www.linkedin.com/in/person-one/
https://www.linkedin.com/in/person-two/
```

The Python dashboard's CSV imports remain available for your own verified/provider evidence. Keep contacts, tokens, and the SQLite store outside the public repository. No private contacts are bundled.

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



## Local chats and saved corrections (2.2.1)

The local plugin exposes find_work_emails (LinkedIn URL-first), record_work_email (explicit user/provider feedback), and check_work_email (opt-in SMTP). It uses the same evidence-only pipeline as the web API, without service URL/token setup in each chat. A new chat must load the updated plugin.

The maintained installation is ~/.codex/leadfinder/plugin. Its runtime and private contact database remain at ~/.local/share/leadfinder. The local marketplace at ~/.codex/leadfinder registers that source under leadfinder-local. Temporary test files and distribution ZIPs are not needed for local access. A plugin-managed cache is created by the host; do not edit that cache directly.

Saved user-confirmed corrections remain private and are not shipped in this repository. The command-line fallback is engine/internal_pipeline.py CONTACTS.json; --record FEEDBACK.json saves explicit feedback. Both use the persistent private database by default. Public research still requires a configured search endpoint or credible source context supplied by the calling chat.


## Review fixes (2.3.0)

The default remains supported-evidence-only. The website checkbox **Include observed-pattern candidates (unverified)**, MCP find_work_emails option include_inferred=true, and CLI --include-inferred explicitly allow an INFERRED candidate when no supported address exists. These candidates remain unverified and require recipient review; bare format guesses remain withheld. Public or confirmed results always take priority.

A unique higher-priority supported address can be selected while other published addresses remain in alternatives. Tied addresses on the same current domain still need review. Explicit employer plus website/domain hints keep a stale public employer mention as a warning, rather than erasing a named address for the requested employer. Ambiguous identities are still blocked.

Company aliases now share normalized pattern caches and saves. Stale employer research URLs are not silently reused. Public website discovery accepts root and locale URLs with validated title/meta company evidence. Immediate sibling headings can attribute mailto links. Pattern variants include hyphenated surname joins and initials.

Optional SMTP attachment checks a promoted fallback once, at most two candidate checks total, through the existing cache and domain rate limits. A rate-limited fallback remains explicitly untested. No sending or SMTP DATA is performed. The engine, API health, plugin manifests, and MCP server use release 2.3.0; version consistency is tested. Contact data stays private.
