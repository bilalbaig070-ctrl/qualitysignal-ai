"""Help center: knowledge base, request tracking, team community and footer."""
import datetime as dt
from pathlib import Path

import streamlit as st

import database as db

BASE = Path(__file__).parent
ARTICLES = {
    "submit": ("Getting started", "Submitting a complaint", "Open Submit a complaint, enter the portal code from the company, describe the problem, accept consent and submit. Keep the complaint ID shown afterwards."),
    "track": ("Getting started", "Tracking your request", "Open Track a request and enter the portal code and complaint ID to see its current status."),
    "workspace": ("Getting started", "Creating a company workspace", "Open Workspace and create an account. You become the Owner. Your portal code is under Settings."),
    "import": ("Product guides", "Importing CSV or Excel", "Owners and Admins can import up to 2,000 rows with `product` and `complaint` columns. Remove personal data first."),
    "priority": ("Product guides", "Categories, priority and grouping", "These are automated suggestions based on rules and text similarity. Your team must verify them."),
    "security": ("Best practices", "Keeping your account safe", "Use a long unique password, change temporary passwords, and rotate the portal code if it is shared by mistake."),
}


def article_page(key: str):
    topic, title, body = ARTICLES[key]
    st.caption(f"Help Center › {topic}")
    st.header(title)
    st.write(body)
    st.divider()
    st.markdown("**Was this article helpful?**")
    voted = st.session_state.setdefault("voted", [])
    c1, c2 = st.columns(2)
    for col, label, up in ((c1, "👍 Yes", True), (c2, "👎 No", False)):
        if col.button(label, key=f"{key}{up}", disabled=key in voted):
            db.vote_article(key, up)
            voted.append(key)
            st.rerun()
    yes, no = db.article_votes(key)
    st.caption(f"{yes} found this helpful, {no} did not")
    related = [t for k, (tp, t, _) in ARTICLES.items() if tp == topic and k != key]
    if related:
        st.markdown("**Related articles:** " + " · ".join(related))


def render_help():
    st.title("How can we help?")
    query = st.text_input("Search", placeholder="Search articles").strip().lower()
    hits = [k for k, (_, t, b) in ARTICLES.items() if query in (t + " " + b).lower()]
    if not hits:
        st.info("No articles found. Try another word.")
        return
    key = st.selectbox("Articles", hits, format_func=lambda k: f"{ARTICLES[k][0]}: {ARTICLES[k][1]}")
    article_page(key)


def render_track():
    st.header("Track a request")
    with st.form("track"):
        code = st.text_input("Company portal code", type="password")
        ref = st.text_input("Complaint ID")
        go = st.form_submit_button("Check status")
    if go:
        company = db.get_company_by_portal_key(code)
        row = None
        if company:
            data = db.get_complaints(company["id"])
            if not data.empty:
                match = data[data["id"] == ref.strip()]
                row = None if match.empty else match.iloc[0]
        if row is None:
            st.error("No request matches that code and ID.")
        else:
            st.success(f"Status: {row['status']} (submitted {row['date']})")


def render_community():
    st.header("Team community")
    user = st.session_state.get("qs_user")
    if not user:
        st.info("Sign in under Workspace to read and post. Posts are visible only to your company.")
        return
    with st.form("post", clear_on_submit=True):
        body = st.text_area("Share an update or ask your team", max_chars=2000)
        send = st.form_submit_button("Post")
    if send:
        try:
            db.add_post(user["company_id"], user["full_name"], body)
        except ValueError as exc:
            st.error(str(exc))
    page = int(st.number_input("Page", min_value=1, value=1))
    posts = db.list_posts(user["company_id"], 10, (page - 1) * 10)
    if not posts:
        st.caption("No posts here yet.")
    for author, text, created in posts:
        with st.container(border=True):
            st.caption(f"{author} · {dt.datetime.fromtimestamp(created):%b %d, %Y}")
            st.text(text)


def render_footer():
    st.divider()
    with st.expander("Common topics"):
        for _, title, _ in ARTICLES.values():
            st.markdown(f"- {title}")
    for label, name in (("Terms of Use (draft)", "TERMS_DRAFT.md"), ("Privacy Notice (draft)", "PRIVACY_DRAFT.md")):
        path = next((p for p in (BASE / "docs" / name, BASE / name) if p.exists()), None)
        if path:
            with st.expander(label):
                st.markdown(path.read_text(encoding="utf-8"))
    st.caption("© 2027 QualitySignal AI")


def apply_style():
    st.markdown("""<style>
    .block-container{max-width:860px}
    .stButton button,.stDownloadButton button,.stFormSubmitButton button{border-radius:999px;font-weight:600}
    button[kind="primary"],button[kind="primaryFormSubmit"]{background:#2463A6;border-color:#2463A6;color:#fff}
    [data-testid="stExpander"]{border-radius:14px}
    </style>""", unsafe_allow_html=True)


def render_plans(contact: str):
    st.header("Plans and demo")
    plans = (("Pilot", "One product line, a short trial period, guided setup."),
             ("Team", "Team roles, import, exports and QA drafts. Price agreed after the pilot."))
    for name, text in plans:
        with st.container(border=True):
            st.subheader(name)
            st.write(text)
    st.subheader("Book a demo")
    if contact:
        st.link_button("Email us", f"mailto:{contact}?subject=QualitySignal%20AI%20demo")
    else:
        st.info("Demo contact is not set up yet.")
    st.subheader("Questions")
    for q, a in (("Is the AI always right?", "No. Category, priority and grouping are suggestions to verify."),
                 ("Who can see our complaints?", "Signed-in members of your company workspace, plus the service operator who manages the database."),
                 ("Can we export our data?", "Yes, as Excel from the Inbox.")):
        with st.expander(q):
            st.write(a)
