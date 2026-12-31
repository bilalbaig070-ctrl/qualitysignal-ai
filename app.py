import pandas as pd
import streamlit as st
import core

st.set_page_config(page_title="QualitySignal AI", page_icon="🔎", layout="wide")
st.title("QualitySignal AI")
import hmac
import os
try:
    secret = st.secrets.get("APP_PASSWORD", "")
except Exception:  # no secrets file locally
    secret = ""
secret = secret or os.getenv("APP_PASSWORD", "")
if secret:
    typed = st.text_input("Password", type="password")
    if not hmac.compare_digest(typed.encode(), secret.encode()):
        st.stop()
st.caption("Product Issue Detection & QA Assistant")
st.info("Independent student/pilot project. Samsung se koi taalluq ya manzoori nahi. Demo data farzi hai.")
up = st.sidebar.file_uploader("CSV/Excel: date, product, complaint", type=["csv", "xlsx"])
if up and st.sidebar.button("Import"):
    try:
        core.save(core.load(pd.read_csv(up) if up.name.endswith(".csv") else pd.read_excel(up)))
        st.success("Import ho gaya.")
    except Exception as e:
        st.error(str(e))
if st.sidebar.button("Load Galaxy demo data"):
    core.save(core.load(pd.read_csv("samsung_demo.csv")))

raw = core.read()
if raw.empty:
    st.write("Sidebar (upar baen >) se data import karein ya demo load karein.")
    st.stop()

@st.cache_data(show_spinner="Analyzing...")
def analyse(data):
    df, mode = core.group(data)
    df["category"] = df.complaint.map(core.categorize)
    return df, mode

df, mode = analyse(raw)
st.caption(f"Similarity: {mode}")
products = st.sidebar.multiselect("Products", sorted(df["product"].unique()))
if products:
    df = df[df["product"].isin(products)]
a, b, c = st.columns(3)
a.metric("Complaints", len(df))
b.metric("Issues", df.issue.nunique())
c.metric("Recurring", int((df.issue.value_counts() > 1).sum()))
overview, data_tab, qa = st.tabs(["Overview", "Complaints", "Bug report & QA"])
overview.bar_chart(df.category.value_counts())
overview.subheader("Emerging issues (last 14 days)")
emerging = core.trends(df)
for i in emerging:
    overview.warning(f"Issue {i}: {df[df.issue == i].complaint.iloc[0]}")
if not emerging:
    overview.write("Koi naya trend nahi.")
data_tab.dataframe(df, hide_index=True)
data_tab.download_button("Download Excel", core.excel(df), "complaints.xlsx")
with qa:
    pick = st.selectbox("Issue", df.issue.value_counts().index, format_func=lambda i: f"{i}: {df[df.issue == i].complaint.iloc[0][:60]}")
    if st.button("Generate bug report + QA checklist"):
        text, how = core.report(df[df.issue == pick])
        st.caption(f"Source: {how}. Engineer se review karwayen.")
        st.text(text)
        st.download_button("Download report", text, "bug_report.txt")
