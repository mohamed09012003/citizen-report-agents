import sys
from pathlib import Path

# The code in src/ imports its own modules by plain name (import database, ...),
# so src/ has to be on Python's search path.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import streamlit as st  # noqa: E402

from database import DB_PATH, get_connection, reset_database  # noqa: E402

st.set_page_config(page_title="CityFix AI", layout="wide")

if not DB_PATH.exists():  # first start: build the simulated city
    reset_database()


DEMOS = {
    "(write your own report)": (None, None),
    "Normal: pothole on Feldstraße": (
        "There's a huge pothole on Feldstraße right in front of the bakery. "
        "A cyclist almost fell this morning!",
        "Feldstraße",
    ),
    "Duplicate: pothole on Ringstraße (ticket #7 exists)": (
        "Deep hole in the asphalt on Ringstraße at the roundabout, my car tyre was damaged",
        "Ringstraße",
    ),
    "Emergency: gas smell near the school": (
        "Strong smell of gas near the school, and I can hear a hissing sound from the pipe.",
        "Schulstraße",
    ),
    "German: garbage on Eichenweg": (
        "Auf dem Eichenweg liegt seit Tagen Müll neben den Tonnen, es stinkt furchtbar.",
        "Eichenweg",
    ),
    "Vague: something is wrong on Mühlenweg": (
        "Something is wrong on my street.",
        "Mühlenweg",
    ),
}


def street_names():
    """All street names, for the dropdown."""
    conn = get_connection()
    names = [
        row["name"] for row in conn.execute("SELECT name FROM streets ORDER BY name")
    ]
    conn.close()
    return names


def load_demo():
    """Called when the demo dropdown changes: fill in the text and street."""
    text, street = DEMOS[st.session_state.demo]
    if text:
        st.session_state.report_text = text
        st.session_state.report_street = street


def page_report():
    st.title("Report a problem")
    st.selectbox("Demo reports", list(DEMOS), key="demo", on_change=load_demo)
    st.text_area("Describe the problem", key="report_text", height=120)
    st.selectbox("Street", street_names(), key="report_street")
    send = st.button("Send report", type="primary")

    if send:
        st.info(
            f"Would send: '{st.session_state.report_text}' "
            f"on {st.session_state.report_street}"
        )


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
