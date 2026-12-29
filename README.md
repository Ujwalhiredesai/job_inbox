# job_inbox

1. Install Python 3.11 or 3.12 (on Windows, tick "Add python.exe to PATH").
2. Paste a free key from https://aistudio.google.com/apikey into `.streamlit/secrets.toml`.
3. Fill in `data/master_resume.md` with true facts only.
4. Windows: double-click `run.bat`. Mac/Linux: run `sh run.sh` in this folder.

Change job titles in `scripts/discover.py` (SEARCHES).

## Optional: online, with a daily search
Push to a **private** GitHub repo (check `.github` is included), deploy `app.py` on
Streamlit Cloud, and set these secrets there: GEMINI_API_KEY, GITHUB_REPO,
GITHUB_TOKEN (fine-grained, this repo only, Contents read/write).
