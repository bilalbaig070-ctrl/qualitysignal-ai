from __future__ import annotations
import io
import os
import time
from pathlib import Path

import pandas as pd
import streamlit as st

import database as db
from core import analyze_dataframe, build_bug_report, emerging_issues, normalize_import
from reports import excel_bytes, pdf_bytes, bug_report_pdf

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"

st.set_page_config(page_title="QualitySignal AI", page_icon="🔎", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
:root { --qs-navy:#16324F; --qs-blue:#2463A6; --qs-teal:#0E8A83; }
.block-container {padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1440px;}
[data-testid="stMetric"] {background:linear-gradient(135deg,#f5f8fc,#ffffff); border:1px solid #e3eaf2; padding:15px 17px; border-radius:14px;}
.qs-hero {padding:24px 26px;border-radius:18px;background:linear-gradient(120deg,#122B45,#1F5B87);color:white;margin-bottom:14px;}
.qs-hero h1 {color:white;margin:0;font-size:2rem;}
.qs-hero p {color:#dbeafe;margin:.45rem 0 0 0;}
.qs-muted {color:#64748b;font-size:.88rem;}
div[data-testid="stTabs"] button {font-weight:600;}
</style>
""", unsafe_allow_html=True)


def safe_secrets(key: str, default: str = "") -> str:
    try:
        value = st.secrets.get(key, default)
        if value:
            return str(value)
    except Exception:
        pass
    return os.getenv(key, default)


def session_user():
    user = st.session_state.get("qs_user")
    if user and time.time() - st.session_state.get("qs_login_time", 0) > 8 * 60 * 60:
        st.session_state.pop("qs_user", None)
        st.session_state.pop("qs_login_time", None)
        return None
    return user


def login_box():
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Company login")
        with st.form("login_form"):
            email = st.text_input("Work email", key="login_email")
            password = st.text_input("Password", type="password", key="login_password")
            submitted = st.form_submit_button("Sign in", use_container_width=True)
        blocked_until = st.session_state.get("qs_blocked_until", 0)
        if submitted:
            if time.time() < blocked_until:
                st.error("Login temporarily locked. Kuch der baad dobara try karein.")
            else:
                user = db.authenticate(email, password)
                if user:
                    st.session_state["qs_user"] = user
                    st.session_state["qs_login_time"] = time.time()
                    st.session_state["qs_fail_count"] = 0
                    st.rerun()
                else:
                    fails = st.session_state.get("qs_fail_count", 0) + 1
                    st.session_state["qs_fail_count"] = fails
                    if fails >= 5:
                        st.session_state["qs_blocked_until"] = time.time() + 60
                        st.session_state["qs_fail_count"] = 0
                        st.error("5 failed attempts. 60 seconds ke liye login pause kar diya gaya hai.")
                    else:
                        st.error(f"Email ya password match nahi hua. Remaining attempts: {5-fails}.")
    with right:
        st.subheader("Create company workspace")
        st.caption("Naya workspace create karne se aap us company ke Owner banenge.")
        with st.form("register_form"):
            company = st.text_input("Company / Team name", key="reg_company")
            full_name = st.text_input("Your full name", key="reg_name")
            email = st.text_input("Work email", key="reg_email")
            pw = st.text_input("Create password (10+ characters)", type="password", key="reg_password")
            pw2 = st.text_input("Confirm password", type="password", key="reg_password_2")
            accepted = st.checkbox("I agree to use this system only with data I am authorized to process.")
            create = st.form_submit_button("Create workspace", use_container_width=True)
        if create:
            if not accepted:
                st.error("Data authorization declaration accept karein.")
            elif pw != pw2:
                st.error("Dono passwords match nahi karte.")
            else:
                try:
                    user = db.create_workspace(company, full_name, email, pw)
                    st.session_state["qs_user"] = user
                    st.session_state["qs_login_time"] = time.time()
                    st.session_state["qs_new_portal_key"] = user["portal_key"]
                    st.success("Workspace create ho gaya.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))


def render_public_portal():
    st.subheader("Customer complaint portal")
    st.write("Customer apni product problem directly submit kar sakta hai. Company portal code company administrator share karega.")
    with st.form("public_complaint_form", clear_on_submit=True):
        portal_key = st.text_input("Company portal code", type="password", help="Company se mila hua secure portal code enter karein.")
        product = st.text_input("Product name *", placeholder="Example: Galaxy Mobile / Smartphone")
        model = st.text_input("Model", placeholder="Example: Model name")
        version = st.text_input("Software version (optional)")
        title = st.text_input("Issue title *", placeholder="Example: Battery drains quickly")
        description = st.text_area("Describe the problem *", height=140, placeholder="Apni problem detail mein likhein. Email, phone number ya password share na karein.")
        frequency = st.selectbox("How often does it happen?", ["Once", "Sometimes", "Often", "Always"])
        consent = st.checkbox("I agree that this complaint can be shared with the company that provided this portal, for product quality analysis. *")
        submit = st.form_submit_button("Submit complaint", type="primary", use_container_width=True)
    if submit:
        if not all([portal_key.strip(), product.strip(), title.strip(), description.strip()]) or len(description.strip()) < 10:
            st.error("Required fields fill karein. Complaint kam az kam 10 characters ki honi chahiye.")
        elif not consent:
            st.error("Complaint submit karne ke liye consent zaroori hai.")
        else:
            company = db.get_company_by_portal_key(portal_key)
            if not company:
                st.error("Company portal code valid nahi hai.")
            else:
                try:
                    complaint_id = db.create_complaint(company["id"], {
                        "product": product, "model": model, "software_version": version,
                        "title": title, "complaint": description, "frequency": frequency,
                        "source_type": "customer_portal", "source_label": "Public customer portal",
                        "rights_status": "customer_consent_recorded", "consent_recorded": True,
                    })
                    st.success(f"Complaint successfully submit ho gayi. Reference ID: {complaint_id}")
                    st.info("Company ki team aapki report review karegi. AI category aur priority sirf suggestions hain.")
                except Exception:
                    st.error("Complaint save nahi ho saki. Dobara try karein ya company administrator se contact karein.")


def load_demo(company_id: str, dataset_name: str, actor_user_id: str = "") -> int:
    datasets = {
        "Samsung-style synthetic": ("samsung_demo_synthetic.csv", "Original synthetic demonstration records; not Samsung customer data"),
        "Apple-style synthetic": ("apple_demo_synthetic.csv", "Original synthetic demonstration records; not Apple customer data"),
        "Generic sample": ("sample_complaints.csv", "Fictional generic sample records"),
    }
    filename, label = datasets[dataset_name]
    data_path = DATA / filename
    if not data_path.exists():
        data_path = BASE / filename
    frame = pd.read_csv(data_path)
    return db.import_complaints(company_id, frame, label,
                                source_type="synthetic_demo", rights_status="original_synthetic_demo_data", actor_user_id=actor_user_id)


def render_company_workspace():
    user = session_user()
    if not user:
        login_box()
        return
    st.success(f"Signed in: {user['full_name']} · {user['company_name']} · {user['role'].title()}")
    top1, top2 = st.columns([5, 1])
    with top2:
        if st.button("Sign out", use_container_width=True):
            st.session_state.pop("qs_user", None)
            st.session_state.pop("qs_login_time", None)
            st.rerun()
    company_id = user["company_id"]
    raw = db.get_complaints(company_id)

    if st.session_state.get("qs_new_portal_key"):
        st.warning("Apne customer portal code ko copy karke sirf authorized customers ko share karein.")
        st.code(st.session_state["qs_new_portal_key"])
        st.session_state.pop("qs_new_portal_key", None)

    tab_overview, tab_complaints, tab_ai, tab_import, tab_settings = st.tabs(
        ["Overview", "Complaints", "AI & QA", "Import data", "Workspace settings"]
    )
    analyzed = analyze_dataframe(raw) if not raw.empty else raw.copy()

    with tab_overview:
        st.subheader("Product quality overview")
        if raw.empty:
            st.info("Abhi complaints nahi hain. Customer portal share karein ya fictional demo data load karein.")
        else:
            f1, f2, f3 = st.columns(3)
            f1.metric("Total complaints", len(analyzed))
            f2.metric("Issue groups", analyzed.issue_group.nunique())
            f3.metric("High priority", int((analyzed.priority == "High").sum()))
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Complaints by category**")
                st.bar_chart(analyzed.category.value_counts())
            with c2:
                st.markdown("**Complaints by priority**")
                st.bar_chart(analyzed.priority.value_counts())
            st.markdown("**Complaints by product**")
            st.bar_chart(analyzed.groupby("product").size().sort_values(ascending=False).head(10))
            emerging = emerging_issues(analyzed)
            st.markdown("**Emerging issues (last 14 days vs previous 14 days)**")
            if emerging.empty:
                st.caption("Current date window mein koi growing issue detect nahi hua.")
            else:
                st.dataframe(emerging, use_container_width=True, hide_index=True)
            st.markdown("**Most repeated issue groups**")
            group_summary = analyzed.groupby(["issue_group", "product", "category"], as_index=False).agg(reports=("id", "count"), example=("complaint", "first"))
            st.dataframe(group_summary.sort_values("reports", ascending=False).head(10), use_container_width=True, hide_index=True)

    with tab_complaints:
        st.subheader("Complaint register")
        if analyzed.empty:
            st.info("Complaints available nahi hain.")
        else:
                        products = st.multiselect("Filter products", sorted(analyzed["product"].dropna().astype(str).unique()))
            categories = st.multiselect("Filter categories", sorted(analyzed["category"].dropna().astype(str).unique()))
)
            view = analyzed.copy()
            if products:
                view = view[view.product.isin(products)]
            if categories:
                view = view[view.category.isin(categories)]
            columns = ["id", "date", "product", "model", "title", "complaint", "category", "priority", "frequency", "status", "issue_group", "rights_status"]
            if view.empty:
                st.info("Selected filters ke mutabiq koi complaint nahi mili.")
            else:
                st.dataframe(view[columns], use_container_width=True, hide_index=True)
                st.download_button("Download Excel", excel_bytes(view), "qualitysignal_complaints.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                st.download_button("Download PDF summary", pdf_bytes("QualitySignal AI — Complaint Register", [f"Company: {user['company_name']}", f"Records in export: {len(view)}"], view), "qualitysignal_complaints.pdf", "application/pdf")
                if user["role"] in {"owner", "admin", "analyst"}:
                    st.markdown("**Update complaint status**")
                    with st.form("status_form"):
                        selected_id = st.selectbox("Complaint", view.id.tolist(), format_func=lambda x: f"{x} — {view.loc[view.id == x, 'title'].iloc[0][:70]}")
                        status = st.selectbox("New status", ["New", "Investigating", "Planned", "Resolved", "Closed"])
                        update_btn = st.form_submit_button("Update status")
                    if update_btn:
                        if db.update_complaint_status(company_id, selected_id, status, user["user_id"]):
                            st.success("Status update ho gaya.")
                            st.rerun()
                        else:
                            st.error("Complaint update nahi hui.")

    with tab_ai:
        st.subheader("AI issue intelligence & QA drafts")
        if analyzed.empty:
            st.info("Pehle complaints submit ya import karein.")
        else:
            groups = sorted(analyzed.issue_group.unique())
            issue = st.selectbox("Select an issue group", groups)
            rows = analyzed[analyzed.issue_group == issue].copy()
            st.write(f"**{len(rows)} complaint(s)** · {rows.iloc[0].category} · Suggested priority: {rows.iloc[0].priority}")
            report = build_bug_report(rows)
            st.text_area("Evidence-based bug report and QA checklist", report, height=360)
            st.download_button("Download bug report (TXT)", report, f"{issue.lower()}_bug_report.txt", "text/plain")
            st.download_button("Download bug report (PDF)", bug_report_pdf(report), f"{issue.lower()}_bug_report.pdf", "application/pdf")
            st.caption("AI/NLP grouping and priority are suggestions. Engineering team must reproduce and verify before treating a draft as a confirmed bug.")

    with tab_import:
        st.subheader("Authorized company data import")
        if user["role"] not in {"owner", "admin"}:
            st.info("Data import sirf Owner ya Admin kar sakta hai.")
        else:
            st.warning("Sirf woh historical records upload karein jinhein process karne ki company ne permission di ho. Customer personal data remove/anonymize karein.")
            up = st.file_uploader("CSV ya Excel file", type=["csv", "xlsx"], key="company_data_upload")
            source_label = st.text_input("Source name", placeholder="Example: Authorized Support Export — Dec 2026")
            rights = st.checkbox("I confirm I have authority to process these records for this company's quality analysis.")
            imported = st.button("Validate and import", type="primary")
            if imported:
                if not up:
                    st.error("Pehle file select karein.")
                elif not rights:
                    st.error("Data authorization confirmation required hai.")
                elif up.size > 10 * 1024 * 1024:
                    st.error("File 10 MB se chhoti honi chahiye.")
                else:
                    try:
                        frame = pd.read_csv(up) if up.name.lower().endswith(".csv") else pd.read_excel(up)
                        validated = normalize_import(frame)
                        count = db.import_complaints(company_id, validated, source_label or up.name, actor_user_id=user["user_id"])
                        st.success(f"{count} complaint records import ho gaye. Source authorization company-attested hai; independently verify nahi ki gayi.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Import nahi hua: {exc}")
            with st.expander("CSV column format"):
                st.code("product,complaint,date,model,software_version,title\nPhone X,Battery drains fast,2026-12-20,Phone X,1.2.0,Battery issue")

    with tab_settings:
        st.subheader("Workspace settings")
        st.write(f"**Company:** {user['company_name']}  \n**Workspace slug:** `{user['slug']}`  \n**Signed-in role:** {user['role']}")
        S = db.session_factory()
        with S() as session:
            company = session.get(db.Company, company_id)
            portal_key = company.portal_key if company else ""
        if user["role"] in {"owner", "admin"}:
            st.markdown("**Customer portal code**")
            st.code(portal_key)
            st.caption("Customer portal tab par yeh code enter karne se complaint aapke company workspace mein save hoti hai. Isay public social media par post na karein.")
        if user["role"] == "owner":
            if st.button("Rotate portal code", help="Purana code turant invalid ho jayega."):
                new_key = db.rotate_portal_key(company_id, user["user_id"])
                st.success("Naya portal code generate ho gaya.")
                st.code(new_key)
            st.divider()
            st.markdown("**Add team member**")
            with st.form("add_team_form"):
                name = st.text_input("Team member name")
                email = st.text_input("Team member email")
                pw = st.text_input("Temporary password (10+ characters)", type="password")
                role = st.selectbox("Role", ["admin", "analyst", "viewer"])
                add = st.form_submit_button("Add team member")
            if add:
                try:
                    db.add_team_member(company_id, name, email, pw, role, user["user_id"])
                    st.success("Team member create ho gaya. Temporary password securely share karein.")
                except Exception as exc:
                    st.error(str(exc))
        st.divider()
        st.markdown("**Data handling**")
        st.caption("Customer portal complaints aur imports isi company workspace ID ke saath store hote hain. Imported records rights status ke saath export mein bhi appear karte hain.")
        if user["role"] in {"owner", "admin"}:
            st.markdown("**Recent audit events**")
            events = db.get_audit_events(company_id, limit=30)
            if events.empty:
                st.caption("No audit events yet.")
            else:
                st.dataframe(events, use_container_width=True, hide_index=True)


def main():
    db_url_from_secrets = safe_secrets("QS_DATABASE_URL")
    if db_url_from_secrets:
        os.environ["QS_DATABASE_URL"] = db_url_from_secrets
    try:
        db.init_db()
    except Exception:
        st.error("Database initialize nahi ho saka. Database URL/settings check karein.")
        st.stop()
    st.markdown('<div class="qs-hero"><h1>QualitySignal AI</h1><p>Product Issue Detection · Customer Feedback Intelligence · QA Assistance</p></div>', unsafe_allow_html=True)
    st.caption("Version 1.0.0 · Independent student/pilot project · No affiliation or endorsement by Apple, Samsung, or any other manufacturer. Brand names, where used, identify demonstration products only.")
    st.caption("Local NLP rules + TF-IDF similarity engine active. External LLM integration is not required for the core workflow.")
    portal_tab, company_tab, about_tab = st.tabs(["Customer Portal", "Company Workspace", "About & Demo"])
    with portal_tab:
        render_public_portal()
    with company_tab:
        render_company_workspace()
    with about_tab:
        st.subheader("What this platform does")
        st.write("QualitySignal AI collects customer complaints, analyzes issues with local NLP and TF-IDF similarity, suggests categories and priority, detects possible recurring trends, and drafts evidence-based bug reports and QA checklists.")
        st.markdown("**Important limitations**")
        st.write("AI outputs are suggestions, not verified hardware/software diagnoses. Company-imported records are marked as company-attested, not independently verified. Synthetic demo records are fictional and must never be represented as actual manufacturer/customer data.")
        st.markdown("**Load demo data**")
        user = session_user()
        if user and user["role"] in {"owner", "admin"}:
            demo_choice = st.selectbox("Choose a clearly fictional dataset", ["Samsung-style synthetic", "Apple-style synthetic", "Generic sample"])
            if st.button("Load selected synthetic demo data into my workspace"):
                try:
                    count = load_demo(user["company_id"], demo_choice, user["user_id"])
                    st.success(f"{count} fictional demo records loaded. Source aur rights label saved hai.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Demo data load nahi hua: {exc}")
        elif not user:
            st.info("Demo data load karne ke liye pehle Company Workspace mein apna account create/login karein.")
        else:
            st.info("Demo records load karne ke liye Owner/Admin permission zaroori hai.")

if __name__ == "__main__":
    main()
