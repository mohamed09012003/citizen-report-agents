import sys
from pathlib import Path
import folium  # noqa: E402
from streamlit_folium import st_folium  # noqa: E402

# The code in src/ imports its own modules by plain name (import database, ...),
# so src/ has to be on Python's search path.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import streamlit as st  # noqa: E402
import pandas as pd
from database import DB_PATH, get_connection, mark_fixed, reset_database  # noqa: E402
from pipeline import process_report  # noqa: E402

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


def show_step(name, info):
    """Called by the pipeline after each step: draw it inside the status box."""
    st.markdown(f"**{name.capitalize()}**")
    if hasattr(info, "model_dump"):  # an agent's form (a Pydantic object)
        st.json(info.model_dump())
    elif isinstance(info, dict):
        st.json(info)
    else:
        st.write(info)


OUTCOME_TEXT = {
    "dispatched": "Ticket created and the nearest free crew assigned",
    "duplicate": "Already known: no new ticket needed",
    "emergency": "Emergency: escalated to a human",
    "manual_review": "Sent to manual review",
}


def show_result(result):
    """Draw the outcome of one report: tiles, the reply, and what the agents did."""
    st.subheader(OUTCOME_TEXT.get(result["outcome"], str(result["outcome"])))

    cols = st.columns(5)
    cols[0].metric("Category", result["category"] or "-")
    cols[1].metric("Urgency", result["urgency"] or "-")
    if result["outcome"] == "duplicate":
        cols[2].metric("Duplicate of", f"#{result['duplicate_of']}")
    else:
        cols[2].metric(
            "Ticket", f"#{result['ticket_id']}" if result["ticket_id"] else "-"
        )
    cols[3].metric("Crew", result["crew"] or "none")
    cols[4].metric("Time", f"{result['seconds']} s")

    if result["outcome"] == "emergency":
        st.error("Emergency: a human takes over. No crew was assigned automatically.")

    if result["reply"]:
        with st.chat_message("assistant"):
            st.write(result["reply"])

    with st.expander("What the agents did"):
        for call in result["tool_calls"]:
            st.markdown(f"**{call['tool']}** `{call['args']}`")
            st.caption(call["result"])
        if result["fallbacks"]:
            st.warning(
                "Python corrected the AI:\n"
                + "\n".join(f"- {note}" for note in result["fallbacks"])
            )
        else:
            st.success("No fallbacks: the AI's decisions were accepted as they were.")


def page_report():
    st.title("Report a problem")
    st.selectbox("Demo reports", list(DEMOS), key="demo", on_change=load_demo)
    st.text_area("Describe the problem", key="report_text", height=120)
    st.selectbox("Street", street_names(), key="report_street")
    send = st.button("Send report", type="primary")

    if send:
        text = st.session_state.report_text.strip()
        if not text:
            st.warning("Please describe the problem first.")
        else:
            with st.status("The agents are working...", expanded=True) as status:
                result = process_report(
                    text, st.session_state.report_street, on_step=show_step
                )
                status.update(label="Done", state="complete")
            st.session_state.result = result  # survives the next rerun

    if "result" in st.session_state:  # shown on every rerun until replaced
        show_result(st.session_state.result)


def show_queue(title, rows, box, empty_text):
    """List the tickets that need a human; box is st.error or st.warning."""
    st.subheader(title)
    if rows.empty:
        st.success(empty_text)
    for row in rows.itertuples():
        box(
            f"**#{row.ticket_id}** {row.category} on **{row.street}**: {row.description}"
        )


URGENCY_COLORS = {
    "emergency": "#dc3c3d",
    "high": "#f18a59",
    "medium": "#fbb315",
    "low": "#0aac23",
}
NOT_RATED = "#8a8a8a"


def show_map():
    """A map with one dot per unfinished ticket, coloured by urgency."""
    conn = get_connection()
    points = pd.read_sql_query(
        """SELECT t.ticket_id, t.category, t.street, t.urgency, t.status,
                  s.latitude, s.longitude
           FROM tickets t JOIN streets s ON s.name = t.street
           WHERE t.status != 'fixed'""",
        conn,
    )
    conn.close()

    city_map = folium.Map(location=[50.9285, 6.9423], zoom_start=13)  # near Cologne
    for p in points.itertuples():
        urgency = p.urgency if isinstance(p.urgency, str) else None
        folium.CircleMarker(
            location=[p.latitude, p.longitude],
            radius=9,
            color=URGENCY_COLORS.get(urgency, NOT_RATED),
            fill=True,
            fill_opacity=0.85,
            tooltip=f"#{p.ticket_id} {p.category} on {p.street} ({urgency or 'not rated'}, {p.status})",
        ).add_to(city_map)

    st.markdown(
        "<span style='color:#dc3c3d'>●</span> emergency &nbsp; "
        "<span style='color:#f18a59'>●</span> high &nbsp; "
        "<span style='color:#fbb315'>●</span> medium &nbsp; "
        "<span style='color:#0aac23'>●</span> low &nbsp; "
        "<span style='color:#8a8a8a'>●</span> not rated (starting data)",
        unsafe_allow_html=True,
    )
    st_folium(city_map, height=420, use_container_width=True, returned_objects=[])


def page_dashboard():
    st.title("Operator dashboard")

    conn = get_connection()
    tickets = pd.read_sql_query("SELECT * FROM tickets ORDER BY ticket_id DESC", conn)
    crews = pd.read_sql_query("SELECT name, available FROM crews", conn)
    conn.close()

    cols = st.columns(5)
    cols[0].metric("Open", int((tickets["status"] == "open").sum()))
    cols[1].metric("Escalated", int((tickets["status"] == "escalated").sum()))
    cols[2].metric("Needs review", int((tickets["status"] == "review").sum()))
    cols[3].metric("Fixed", int((tickets["status"] == "fixed").sum()))
    cols[4].metric("Free crews", f"{int(crews['available'].sum())} / {len(crews)}")

    left, right = st.columns(2)
    with left:
        show_queue(
            "Emergency queue",
            tickets[tickets["status"] == "escalated"],
            st.error,
            "No emergencies waiting.",
        )
    with right:
        show_queue(
            "Needs manual review",
            tickets[tickets["status"] == "review"],
            st.warning,
            "Nothing to review.",
        )

    st.subheader("Map of unfinished tickets")
    show_map()

    st.subheader("All tickets")
    st.dataframe(tickets, hide_index=True, width="stretch")

    st.subheader("Mark a ticket as fixed")
    unfixed = tickets[tickets["status"] != "fixed"]
    labels = {
        row.ticket_id: f"#{row.ticket_id} {row.category} on {row.street} ({row.status})"
        for row in unfixed.itertuples()
    }
    if not labels:
        st.info("Every ticket is fixed.")
    else:
        chosen = st.selectbox("Ticket", list(labels), format_func=labels.get)
        if st.button("Mark as fixed"):
            mark_fixed(int(chosen))
            st.toast(f"Ticket #{chosen} fixed. The crew is free again.")
            st.rerun()  # redraw the page with the new data


RESULTS_DIR = Path(__file__).resolve().parent / "results"


def page_results():
    st.title("Evaluation results")
    metrics_file = RESULTS_DIR / "metrics.md"
    if not metrics_file.exists():
        st.warning("No results yet. Run `python src/evaluate.py` first.")
        return

    # metrics.md starts with its own heading, which the page title already covers
    st.markdown("\n".join(metrics_file.read_text(encoding="utf-8").splitlines()[1:]))

    st.subheader("Baseline vs agents")
    st.image(str(RESULTS_DIR / "comparison.png"), width="stretch")
    st.caption(
        "Both systems are close on most metrics. The agents' advantage is not "
        "accuracy: they also create tickets, assign crews and write the reply."
    )

    st.subheader("Where the agents go wrong")
    left, right = st.columns(2)
    left.image(str(RESULTS_DIR / "confusion_urgency.png"), width="stretch")
    right.image(str(RESULTS_DIR / "confusion_category.png"), width="stretch")
    st.caption(
        "Urgency is the weak spot: the agents lean towards 'medium'. "
        "Category mistakes all fall into the catch-all 'other'."
    )

    with st.expander("Every report where the agents were wrong"):
        mistakes = pd.read_csv(RESULTS_DIR / "agent_mistakes.csv", encoding="utf-8-sig")
        st.dataframe(mistakes, hide_index=True, width="stretch")


PIPELINE = r"""
digraph {
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, penwidth=1.5];
  edge [fontname="Helvetica", fontsize=10];

  report   [label="Citizen report\n(free text + street)", fillcolor="#f2f2f2", color="#999999"];
  intake   [label="1. Intake agent (AI)\nunderstands the report", fillcolor="#cce3fd", color="#257de0"];
  triage   [label="2. Triage agent (AI)\ncategory, urgency, duplicate?\ntool: find_similar_tickets", fillcolor="#cce3fd", color="#257de0"];
  safety   [label="Safety net (Python)\nemergency keywords", fillcolor="#fcd9c4", color="#f47230"];
  escalate [label="Emergency: ticket 'escalated'\nno crew, a human takes over\nreply starts with 'call 112'", fillcolor="#f9d3d3", color="#dc3c3d"];
  dup      [label="Duplicate check (Python)\nopen ticket, same street\nand category?", fillcolor="#fcd9c4", color="#f47230"];
  known    [label="Duplicate: no new ticket", fillcolor="#f2f2f2", color="#999999"];
  dispatch [label="3. Dispatch agent (AI)\ntools: get_categories,\nget_available_crews, create_ticket", fillcolor="#cce3fd", color="#257de0"];
  verify   [label="Ticket check (Python)\nreads the ticket number from the\ntool result, else fallback dispatch", fillcolor="#fcd9c4", color="#f47230"];
  reply    [label="4. Reply agent (AI)\nwrites the message", fillcolor="#cce3fd", color="#257de0"];
  review   [label="Manual review: ticket 'review'\nwhen an agent fails", fillcolor="#f9d3d3", color="#dc3c3d"];

  report -> intake -> triage -> safety;
  safety -> escalate [label="emergency"];
  safety -> dup [label="no emergency"];
  dup -> known [label="confirmed"];
  dup -> dispatch [label="new problem"];
  dispatch -> verify -> reply;
  intake -> review [style=dashed, label="fails"];
  triage -> review [style=dashed];
}
"""


def page_how():
    st.title("How it works")
    st.graphviz_chart(PIPELINE, width="stretch")
    st.caption("Blue: AI agents. Orange: plain Python rules. Red: a human takes over.")

    left, right = st.columns(2)
    left.markdown(
        "**The AI decides**\n"
        "- what the report means\n"
        "- the category and the urgency\n"
        "- whether it looks like a duplicate\n"
        "- which crew to ask for\n"
        "- the wording of the reply"
    )
    right.markdown(
        "**Python decides**\n"
        "- whether it is an emergency (keywords)\n"
        "- whether a duplicate claim is true\n"
        "- the real ticket number (from the tool result)\n"
        "- what gets saved, and the fallbacks\n"
        "- the 'call 112' line"
    )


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
