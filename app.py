import base64
import json
from pathlib import Path

import requests
import streamlit as st

from tailor import new_numbers, tailor, to_docx

st.set_page_config(page_title="Job Inbox", page_icon="📬", layout="wide")

ROOT = Path(__file__).resolve().parent
JOBS_FILE = ROOT / "data" / "jobs.json"      # written only by daily_sync.py
STATUS_FILE = ROOT / "data" / "status.json"  # written only by this app
STATUSES = ["New", "Ready to Apply", "Applied", "Interviewing", "Archived"]


def secret(name):
    try:
        return st.secrets[name]
    except Exception:  # no secrets file when running locally
        return None


TOKEN, REPO = secret("GITHUB_TOKEN"), secret("GITHUB_REPO")


def github(method, **kwargs):
    r = requests.request(
        method,
        f"https://api.github.com/repos/{REPO}/contents/data/status.json",
        headers={"Authorization": f"Bearer {TOKEN}"},
        timeout=20,
        **kwargs,
    )
    if method == "GET" and r.status_code == 404:
        return None  # first run
    r.raise_for_status()
    return r.json()


def load_statuses():
    """Return (statuses, sha). Uses GitHub when configured, else the local file."""
    if TOKEN and REPO:
        f = github("GET")
        if f is None:
            return {}, None
        return json.loads(base64.b64decode(f["content"])), f["sha"]
    if STATUS_FILE.exists():
        return json.loads(STATUS_FILE.read_text(encoding="utf-8")), None
    return {}, None


def set_status(job_id):
    try:
        statuses, sha = load_statuses()  # reload so nothing newer is overwritten
        statuses[job_id] = st.session_state[f"status_{job_id}"]
        text = json.dumps(statuses, indent=2)
        if TOKEN and REPO:
            body = {"message": "status update",
                    "content": base64.b64encode(text.encode()).decode()}
            if sha:
                body["sha"] = sha
            github("PUT", json=body)
        else:
            STATUS_FILE.parent.mkdir(exist_ok=True)
            STATUS_FILE.write_text(text, encoding="utf-8")
    except Exception as e:
        st.session_state["save_error"] = str(e)


def tailor_panel(key, jd):
    """Button, then the tailored résumé, cover note, gaps and prep."""
    if st.button("✨ Tailor my résumé", key=f"t_{key}", type="primary", disabled=not jd):
        api_key = secret("GEMINI_API_KEY")
        if not api_key:
            st.error("Add GEMINI_API_KEY to your Streamlit secrets.")
        else:
            try:
                with st.spinner("Tailoring..."):
                    st.session_state[f"r_{key}"] = tailor(
                        jd, api_key, secret("GEMINI_MODEL") or "gemini-3.5-flash-lite")
            except Exception as e:
                st.error(f"Tailoring failed: {e}")
    r = st.session_state.get(f"r_{key}")
    if not r:
        return
    st.write(f"**Fit: {r['fit_score']}/10**")
    for gap in r["gaps"]:
        st.warning(gap)
    edited = st.text_area("Résumé (read and edit before downloading)", r["resume"],
                          height=400, key=f"e_{key}")
    extra = new_numbers(edited)
    if extra:
        st.error("Check these numbers, they aren't in your master résumé: " + ", ".join(extra))
    st.download_button("⬇️ Download .docx", to_docx(edited), "resume.docx", key=f"d_{key}")
    st.caption("Cover note")
    st.code(r["cover_note"], language=None, wrap_lines=True)
    st.caption("Likely interview questions")
    for q in r["prep"]:
        st.markdown(f"- {q}")


jobs = json.loads(JOBS_FILE.read_text(encoding="utf-8")) if JOBS_FILE.exists() else []
try:
    statuses, _ = load_statuses()
except Exception as e:
    st.error(f"Couldn't load your statuses: {e}")
    st.stop()
for j in jobs:
    j["status"] = statuses.get(j["id"], j.get("status", "New"))

if "save_error" in st.session_state:
    st.error(f"Status not saved: {st.session_state.pop('save_error')}")

st.sidebar.title("📬 Job Inbox")
status_filter = st.sidebar.selectbox("Filter by status", ["All"] + STATUSES)
min_score = st.sidebar.slider("Minimum fit score", 1, 10, 4)
search = st.sidebar.text_input("Search company or role").lower()
show_closed = st.sidebar.checkbox("Show closed roles")

shown = [
    j for j in jobs
    if (status_filter == "All" or j["status"] == status_filter)
    and (status_filter != "All" or j["status"] != "Archived")
    and j["fit_score"] >= min_score
    and (show_closed or not j.get("closed"))
    and search in f"{j['company']} {j['role']}".lower()
]
shown.sort(key=lambda j: j["fit_score"], reverse=True)

st.title("📬 Job Inbox")
for col, label, value in zip(
    st.columns(4),
    ["New", "Applied", "Interviewing", "Total tracked"],
    [sum(j["status"] == s for j in jobs) for s in ("New", "Applied", "Interviewing")] + [len(jobs)],
):
    col.metric(label, value, border=True)

inbox, paste = st.tabs(["Inbox", "Paste any job"])
with paste:
    st.write("Found a role on LinkedIn, Naukri or elsewhere? Paste its description.")
    tailor_panel("paste", st.text_area("Job description", height=200))
with inbox:
    st.caption(f"Showing {len(shown)} of {len(jobs)} tracked roles")
    if not shown:
        st.info("No jobs match your current filters.")

    for job in shown:
        with st.container(border=True):
            col1, col2 = st.columns([3, 1])
            with col1:
                st.subheader(f"{job['role']} — {job['company']}")
                closed = "  |  🚫 Closed" if job.get("closed") else ""
                st.write(f"📍 {job['location']}  |  ⭐ {job['fit_score']}/10{closed}")
            with col2:
                st.link_button("Apply on official site ↗", job["apply_url"], use_container_width=True)

            with st.container():
                options = STATUSES if job["status"] in STATUSES else STATUSES + [job["status"]]
                st.selectbox("Status", options, index=options.index(job["status"]),
                             key=f"status_{job['id']}", on_change=set_status, args=(job["id"],))
            with st.expander("✨ Tailor, prep and job description"):
                tailor_panel(job["id"], job.get("description"))
                for h in job.get("highlights", []):
                    st.markdown(f"- {h}")
                if job.get("description"):
                    st.divider()
                    st.text(job["description"])
