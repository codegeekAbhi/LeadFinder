import csv
import io
import json
import os
from urllib.parse import quote_plus

import streamlit as st

from database import connect
from email_finder import apply_feedback, search
from evidence import STATUSES, import_csv, record
from search_providers import search_public

st.set_page_config(page_title="LeadFinder", page_icon="✉️", layout="centered")
st.title("LeadFinder")
find_tab, history_tab = st.tabs(["Find Email", "Search History"])


def lookup(params, refresh=False):
    try:
        with st.spinner("Checking sources and mail routing…"):
            st.session_state["result"] = search(**params, refresh=refresh)
            st.session_state["params"] = params
    except (ValueError, OSError) as exc:
        st.error(str(exc))


def display(result):
    st.subheader(result["name"])
    st.caption(" · ".join(x for x in (result["company"], result["title"]) if x))
    st.markdown("**" + result["status"] + "**")
    if result.get("message"):
        st.info(result["message"])
    if result["candidates"]:
        st.code(result["candidates"][0]["email"], language=None)
        if result["candidates"][0]["evidence"]:
            st.caption(result["candidates"][0]["evidence"])
        for item in result["candidates"][1:]:
            st.write(item["status"])
            st.code(item["email"], language=None)
    st.caption(" · ".join(x for x in (
        result["domain"], result["pattern"], result["routing"],
        "Checked " + result["checked"][:10], "Cached" if result.get("cache") else ""
    ) if x))
    st.caption("Mail routing checks apply to the domain. Inferred addresses require review.")
    st.link_button("Open LinkedIn profile", result["profile"])
    for i, source in enumerate(result["sources"], 1):
        st.link_button(f"Open source {i}", source)
    if result["errors"]:
        with st.expander("Unavailable sources"):
            for error in result["errors"]:
                st.text(error)
    if result["domain"] and result["company"]:
        st.caption("Saved automatically in Search History.")


with find_tab:
    endpoint = os.getenv("LEADFINDER_SEARCH_URL", "")
    with st.form("find"):
        name = st.text_input("Full name")
        profile = st.text_input("LinkedIn profile URL", placeholder="https://www.linkedin.com/in/…")
        company = st.text_input("Company name (optional)")
        website = st.text_input("Company website or domain (optional)")
        with st.expander("Research sources and address evidence"):
            mail_domain = st.text_input("Business email domain, if different from the website")
            sources = st.text_area("Public source URLs, one per line")
            evidence = st.text_area("Known employee examples, one per line",
                                    placeholder="Jane Smith | jane.smith@example.com")
            confirmed = st.text_input("Address you have confirmed for this person")
        submitted = st.form_submit_button("Find Work Email", type="primary")
        research = st.form_submit_button("Find public sources") if endpoint else False
    if research and name and profile:
        try:
            query = f'"{name}" "{company}" work email' if company else f'"{name}" "{profile.rstrip("/")}" employer'
            st.session_state["research"] = search_public(endpoint, query)
        except (OSError, ValueError) as exc:
            st.session_state.pop("research", None)
            st.warning(str(exc))
    if "research" in st.session_state:
        with st.expander("Public search results", expanded=research):
            if not st.session_state["research"]:
                st.info("No public results. Try entering the company or a public source URL.")
            for title, url, snippet in st.session_state["research"]:
                st.link_button(title or url, url)
                st.text(snippet)
            if st.session_state["research"]:
                st.caption("Use the result that matches the exact profile. Enter its employer or paste its public source URL.")
    if submitted:
        manual = []
        for line in evidence.splitlines():
            fields = [x.strip() for x in line.split("|", 1)]
            if len(fields) == 2 and all(fields):
                manual.append((*fields, "User-provided"))
        st.session_state.pop("result", None)
        lookup(dict(name=name, profile=profile, company=company, website=website,
                    email_domain=mail_domain, sources=sources.splitlines(),
                    manual=manual, confirmed=confirmed))
    if st.session_state.get("result"):
        result = st.session_state["result"]
        if st.button("Refresh result"):
            lookup(st.session_state["params"], refresh=True)
            result = st.session_state["result"]
        display(result)
        if result["candidates"]:
            with st.expander("Optional SMTP check"):
                st.caption("Checks one candidate and one random address at its mail server. Results describe server acceptance.")
                smtp_address = st.selectbox("Address to check", [c["email"] for c in result["candidates"]], key="smtp_address")
                smtp_sender = st.text_input("Your email address for the envelope sender", key="smtp_sender")
                if st.button("Check selected address via SMTP"):
                    from smtp_checks import check
                    with st.spinner("Checking mail server…"):
                        observation = check(smtp_address, smtp_sender)
                    if observation["status"] in {"CATCH_ALL", "INCONCLUSIVE"}:
                        st.warning("Risky delivery: " + observation["status"].replace("_", " ").lower())
                    else:
                        st.write(observation["status"])
                    st.caption(observation["detail"])
                    st.caption("Checked " + observation["checked"])
                    with st.expander("SMTP check log"):
                        st.json(observation["log"])
        if result["company"] and result["candidates"]:
            with st.form("feedback"):
                address = st.selectbox("Work address to update", [i["email"] for i in result["candidates"]])
                status = st.selectbox("Address feedback", STATUSES[1:])
                if st.form_submit_button("Save feedback"):
                    record(result["profile"], result["company"], address, status, "User feedback")
                    with connect() as db:
                        st.session_state["result"] = apply_feedback(result, db)
                    st.rerun()
    if name:
        query = quote_plus(f'"{name}" "{company}" work email' if company else f'"{name}" company LinkedIn')
        st.link_button("Search public web in browser", "https://www.google.com/search?q=" + query)

with history_tab:
    with st.expander("Import work addresses"):
        upload = st.file_uploader("CSV with linkedin_url, company, email and optional source", type="csv")
        if upload and st.button("Import provider results"):
            try:
                count, errors = import_csv(upload.getvalue().decode("utf-8-sig"))
                st.success(f"Imported {count} new addresses.")
                if errors:
                    st.warning("Skipped invalid rows " + ", ".join(map(str, errors)))
            except (ValueError, UnicodeError) as exc:
                st.error(str(exc))
    with connect() as db:
        history = [(row["id"], apply_feedback(json.loads(row["result"]), db)) for row in db.execute(
            "SELECT id,result FROM contacts ORDER BY updated_at DESC")]
    n = st.text_input("Search by name", key="history_name").strip().casefold()
    c = st.text_input("Search by company", key="history_company").strip().casefold()
    statuses = st.multiselect("Confidence status", sorted({r["status"] for _, r in history}))
    matching = {cid: r for cid, r in history if n in r["name"].casefold()
                and c in r["company"].casefold() and (not statuses or r["status"] in statuses)}
    if not matching:
        st.info("No matching saved contacts.")
    else:
        rows = {cid: {
            "Name": r["name"], "Company": r["company"], "LinkedIn": r["profile"],
            "Email": r["candidates"][0]["email"] if r["candidates"] else "",
            "Confidence": r["status"], "Last checked": r["checked"][:10],
        } for cid, r in matching.items()}
        st.dataframe(list(rows.values()), hide_index=True)
        selected = st.multiselect("Select records", list(matching),
                                  format_func=lambda cid: f'{rows[cid]["Name"]} · {rows[cid]["Company"]}')
        if selected:
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=list(next(iter(rows.values()))))
            writer.writeheader()
            for cid in selected:
                writer.writerow({k: "'" + v if v.startswith(("=", "+", "-", "@", "\t", "\r")) else v
                                 for k, v in rows[cid].items()})
            st.download_button("Export selected CSV", output.getvalue(), "leadfinder.csv", "text/csv")
        if len(selected) == 1:
            cid = selected[0]
            r = matching[cid]
            if rows[cid]["Email"]:
                st.code(rows[cid]["Email"], language=None)
            if st.button("Refresh selected result"):
                lookup(dict(name=r["name"], profile=r["profile"], company=r["company"],
                            website=r["website"], email_domain=r["domain"],
                            sources=r.get("research_urls", r["sources"])), refresh=True)
                st.rerun()
        if selected and st.checkbox("Confirm deletion of selected records"):
            if st.button("Delete selected"):
                with connect() as db:
                    db.executemany("DELETE FROM contacts WHERE id=?", [(cid,) for cid in selected])
                st.session_state.pop("result", None)
                st.rerun()
