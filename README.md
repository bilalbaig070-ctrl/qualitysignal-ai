# QualitySignal AI 1.2
Complaint intake, triage, trend detection and QA drafts.

## Run
    pip install -r requirements.txt
    streamlit run app.py
Test: `python -m unittest discover -s tests -t . -v`

## Deploy (Streamlit Community Cloud)
1. Push all files to GitHub; main file is `app.py`.
2. Create a PostgreSQL database (e.g. Supabase or Neon).
3. In Secrets set `QS_DATABASE_URL = "postgresql://..."`.
4. Create your workspace, then set `QS_ALLOW_SIGNUP = "false"`.
5. Enable database backups and test a restore before using real data.

## Before selling
Not included: billing, email verification/reset, two-factor login, notifications, API integrations, independent security audit.
