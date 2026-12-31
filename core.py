"""QualitySignal AI text analysis: transparent local NLP, grouping and trend utilities."""
from __future__ import annotations
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable
import pandas as pd

CATEGORY_PATTERNS = {
    "Crash / Restart": [r"\bcrash(?:es|ed)?\b", r"\brestart(?:s|ed|ing)?\b", r"\breboot(?:s|ed|ing)?\b", r"band ho jata", r"khud band", r"restart hota", r"bar bar restart", r"app closes", r"unexpectedly closes"],
    "Charging": [r"not charging", r"won't charge", r"will not charge", r"charging issue", r"charge nahi", r"charge nahin", r"charge nhi", r"charge nahi ho", r"charge nahi hot", r"charge nahi ho raha", r"charge nai", r"charging case", r"not charge", r"charge nahi kar",
                 r"\bcharger\b", r"charg(?:es|ing) (?:very )?slow", r"charging (?:stops|port|notification)", r"(?:fast|wireless) charging", r"fully charge", r"shows charging"],
    "Battery": [r"\bbattery\b", r"battery drain", r"battery backup", r"backup kam", r"backup nahi", r"jaldi khatam", r"charge jaldi khatam", r"battery life", r"power runs out", r"full charge", r"battery low"],
    "Camera": [r"\bcamera\b", r"photo", r"video recording", r"picture quality", r"selfie", r"lens"],
    "Display": [r"\bscreen\b", r"\bdisplay\b", r"flicker", r"flickering", r"brightness", r"pixels", r"touch not responding", r"touch issue"],
    "Audio": [r"\baudio\b", r"speaker", r"microphone", r"mic not", r"sound", r"volume", r"earbud sound", r"headphone"],
    "Connectivity": [r"\bwifi\b", r"wi-fi", r"bluetooth", r"network", r"wireless network", r"router", r"network disconnect", r"disconnects", r"signal drop", r"internet connect", r"pairing issue", r"mobile data"],
    "Login / Account": [r"\blogin\b", r"\bsign in\b", r"password", r"otp", r"account locked", r"verification code", r"log in"],
    "Performance": [r"\bslow\b", r"\blag\b", r"\bfreeze\b", r"\bfreezing\b", r"hangs", r"hanging", r"response time", r"takes too long", r"bohat slow", r"dheema"],
    "Software / Update": [r"software update", r"after update", r"update ke baad", r"update k baad", r"firmware", r"installation failed", r"install nahi", r"app update"],
    "Hardware / Heating": [r"overheat", r"overheating", r"heating", r"garam", r"heat hot", r"physical damage", r"button stuck", r"port damaged", r"\bhot\b", r"\bwarm\b", r"temperature", r"\btemperature warning\b", r"\bheats\b"],
}


def redact_text(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[email removed]", text)
    def phone(m):
        v = m.group(0)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) or sum(ch.isdigit() for ch in v) < 9:
            return v
        return "[phone removed]"
    text = re.sub(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)", phone, text)
    return text.strip()


def categorize(text: str) -> tuple[str, float]:
    value = str(text or "").lower()
    scores: dict[str, int] = {}
    for category, patterns in CATEGORY_PATTERNS.items():
        score = 0
        for p in patterns:
            if re.search(p, value, flags=re.I):
                score += 2 if "\\b" in p or p.startswith("\\b") else 1
        scores[category] = score
    # Restart/crash takes precedence over charging/battery when both appear.
    if scores.get("Crash / Restart", 0) > 0:
        return "Crash / Restart", min(0.95, 0.65 + 0.06 * scores["Crash / Restart"])
    best = max(scores, key=scores.get)
    total = sum(scores.values())
    if scores[best] == 0:
        return "Other", 0.35
    second = sorted(scores.values(), reverse=True)[1] if len(scores) > 1 else 0
    confidence = min(0.95, 0.55 + 0.1 * (scores[best] - second) + 0.04 * scores[best])
    return best, round(confidence, 2)


def suggest_priority(text: str, frequency: str = "Sometimes") -> str:
    t = str(text or "").lower()
    high_terms = ["overheat", "overheating", "garam", "restart", "reboot", "crash", "not turning on", "no power", "data loss", "cannot use", "can't use", "bilkul kaam nahi", "band ho jata"]
    if any(term in t for term in high_terms):
        return "High"
    if frequency.lower() in {"always", "often", "daily", "har waqt", "roz"}:
        return "High"
    medium_terms = ["battery", "charging", "not charging", "slow", "lag", "disconnect", "flicker", "login", "update"]
    if any(term in t for term in medium_terms) or frequency.lower() in {"sometimes", "kabhi kabhi"}:
        return "Medium"
    return "Low"


def normalize_import(frame: pd.DataFrame) -> pd.DataFrame:
    df = frame.copy()
    df.columns = [re.sub(r"[^a-z0-9_]+", "_", str(c).strip().lower()).strip("_") for c in df.columns]
    aliases = {"device": "product", "product_name": "product", "issue": "complaint", "description": "complaint", "problem": "complaint", "issue_description": "complaint", "model_name": "model", "version": "software_version"}
    df = df.rename(columns={k: v for k, v in aliases.items() if k in df.columns and v not in df.columns})
    if not {"product", "complaint"}.issubset(df.columns):
        raise ValueError("CSV/Excel needs 'product' and 'complaint' columns ('description' also works).")
    for col in ["date", "model", "software_version", "title"]:
        if col not in df.columns:
            df[col] = ""
    df = df[["date", "product", "model", "software_version", "title", "complaint"]]
    df = df.dropna(subset=["product", "complaint"])
    for col in df.columns:
        df[col] = df[col].fillna("").astype(str).str.strip()
    df = df[(df["product"] != "") & (df["complaint"] != "")]
    dates = pd.to_datetime(df["date"].replace("", pd.NA), errors="coerce")
    df["date"] = dates.dt.strftime("%Y-%m-%d").fillna(pd.Timestamp.now().strftime("%Y-%m-%d"))
    if len(df) > 2000:
        raise ValueError("Maximum 2,000 rows per import.")
    if (df.complaint.str.len() > 5000).any():
        raise ValueError("A complaint exceeds 5,000 characters.")
    return df.reset_index(drop=True)


def _similarity_groups(df: pd.DataFrame, threshold: float = 0.48) -> list[str]:
    if df.empty:
        return []
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        texts = (df["title"].fillna("") + " " + df["complaint"].fillna("")).tolist()
        matrix = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=1, sublinear_tf=True).fit_transform(texts)
        sim = cosine_similarity(matrix)
    except Exception:
        sim = None
    parent = list(range(len(df)))
    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    records = df.to_dict("records")
    buckets: dict[tuple[str, str], list[int]] = {}
    for n, r in enumerate(records):
        buckets.setdefault((str(r["product"]).strip().lower(), str(r["category"])), []).append(n)
    for members in buckets.values():
        for pos, i in enumerate(members):
          for j in members[pos + 1:]:
            model_i = str(records[i].get("model", "")).strip().lower()
            model_j = str(records[j].get("model", "")).strip().lower()
            same_model = not (model_i and model_j and model_i != model_j)
            if not same_model:
                continue
            if sim is not None:
                score = float(sim[i, j])
            else:
                a = set(re.findall(r"\w+", texts[i].lower()))
                b = set(re.findall(r"\w+", texts[j].lower()))
                score = len(a & b) / len(a | b) if a | b else 0
            if score >= threshold:
                union(i, j)
    roots: dict[int, int] = {}
    labels = []
    for i in range(len(df)):
        root = find(i)
        if root not in roots:
            roots[root] = len(roots) + 1
        labels.append(f"ISSUE-{roots[root]:03d}")
    return labels


def analyze_dataframe(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    df = frame.copy().reset_index(drop=True)
    if "title" not in df:
        df["title"] = ""
    if "model" not in df:
        df["model"] = ""
    if "category" not in df:
        df["category"] = ""
    result = df["complaint"].map(categorize)
    df["category"] = [r[0] for r in result]
    df["confidence"] = [r[1] for r in result]
    if "priority" not in df:
        df["priority"] = [suggest_priority(t) for t in df["complaint"]]
    if "issue_group" not in df:
        df["issue_group"] = _similarity_groups(df)
    return df


def emerging_issues(df: pd.DataFrame, days: int = 14, today=None) -> pd.DataFrame:
    if df.empty or "date" not in df:
        return pd.DataFrame(columns=["issue_group", "recent_count", "previous_count", "change"])
    now = pd.Timestamp(today or datetime.now(timezone.utc).date()).normalize()
    dates = pd.to_datetime(df["date"], errors="coerce")
    recent_mask = (dates > now - pd.Timedelta(days=days)) & (dates < now + pd.Timedelta(days=1))
    previous_mask = (dates <= now - pd.Timedelta(days=days)) & (dates > now - pd.Timedelta(days=2 * days))
    recent = df.loc[recent_mask].groupby("issue_group").size()
    previous = df.loc[previous_mask].groupby("issue_group").size()
    records = []
    for issue, count in recent.items():
        old = int(previous.get(issue, 0))
        if int(count) >= 2 and int(count) > old:
            records.append({"issue_group": issue, "recent_count": int(count), "previous_count": old, "change": int(count) - old})
    return pd.DataFrame(records).sort_values("recent_count", ascending=False) if records else pd.DataFrame(columns=["issue_group", "recent_count", "previous_count", "change"])


def build_bug_report(rows: pd.DataFrame) -> str:
    if rows.empty:
        return "No complaint evidence available."
    first = rows.iloc[0]
    examples = rows["complaint"].head(8).tolist()
    checklist = [
        "[ ] Confirm affected product, model and software version.",
        "[ ] Reproduce the issue using the supplied customer evidence.",
        "[ ] Record exact steps, expected result and actual result.",
        "[ ] Test on other supported models/versions where applicable.",
        "[ ] Check logs and diagnostics with authorized engineering tools.",
        "[ ] Verify the fix and run relevant regression tests.",
    ]
    text = [
        "QUALITYSIGNAL AI — DRAFT BUG REPORT",
        f"Issue group: {first.get('issue_group', 'Not assigned')}",
        f"Product: {first.get('product', 'Not supplied')}",
        f"Model: {first.get('model', '') or 'Not supplied'}",
        f"Software version: {first.get('software_version', '') or 'Not supplied'}",
        f"Category: {first.get('category', 'Other')}",
        f"Suggested priority: {first.get('priority', 'Unassessed')} (human review required)",
        f"Reports in group: {len(rows)}",
        "\nProblem summary:",
        "Repeated customer reports indicate a possible product issue. This draft summarizes submitted evidence; it does not prove a hardware/software defect.",
        "\nCustomer evidence examples:",
        *[f"- {x}" for x in examples],
        "\nUnknown / not provided:",
        "- Reproduction steps, logs, device diagnostics, expected result and confirmed root cause.",
        "\nQA CHECKLIST:",
        *checklist,
        "\nReview note: Engineering owner must verify and approve before creating an official bug ticket.",
    ]
    return "\n".join(text)
