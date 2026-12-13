import sys
from pathlib import Path

# The code in src/ imports its own modules by plain name (import database, ...),
# so src/ has to be on Python's search path.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import streamlit as st  # noqa: E402

from database import DB_PATH, reset_database  # noqa: E402

st.set_page_config(page_title="CityFix AI", layout="wide")

if not DB_PATH.exists():  # first start: build the simulated city
    reset_database()


def page_report():
    st.title("Report a problem")
    st.write("Coming in the next step.")


def page_dashboard():
    st.title("Operator dashboard")
    st.write("Coming later.")


def page_results():
    st.title("Evaluation results")
    st.write("Coming later.")


def page_how():
    st.title("How it works")
    st.write("Coming later.")


PAGES = {
    "Report a problem": page_report,
    "Operator dashboard": page_dashboard,
    "Evaluation results": page_results,
    "How it works": page_how,
}

st.sidebar.title("CityFix AI")
choice = st.sidebar.radio("Page", list(PAGES))
if st.sidebar.button("Reset city"):
    reset_database()
    st.sidebar.success("City reset to the starting state.")

PAGES[choice]()  # run the chosen page
