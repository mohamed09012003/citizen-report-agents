import time
from agents import AgentError, intake_agent, triage_agent
from database import department_for_category, get_connection, save_ticket

# Words that signal danger to life. If one appears, a human must look at the report.
EMERGENCY_KEYWORDS = [
    "gas",
    "spark",
    "fire",
    "smoke",
    "chemical",
    "explosion",
    "power line",
    "collapsed",
    "flooding",
    "burst",
    "funken",
    "feuer",
    "rauch",
    "gasgeruch",  # German
]


def find_emergency_keyword(text):
    """Return the first emergency keyword found in the text, or None."""
    text = text.lower()
    for word in EMERGENCY_KEYWORDS:
        if word in text:
            return word
    return None


def confirm_duplicate(ticket_id, street, category):
    """Check in the database that the AI's duplicate claim is true."""
    if ticket_id is None:
        return False
    conn = get_connection()
    row = conn.execute(
        """SELECT 1 FROM tickets
           WHERE ticket_id = ? AND status = 'open'
             AND LOWER(street) = LOWER(?) AND category = ?""",
        (ticket_id, street, category),
    ).fetchone()
    conn.close()
    return row is not None


def _finish(result, start):
    """Add the elapsed time to the result and return it."""
    result["seconds"] = round(time.time() - start, 1)
    return result


def _send_to_review(result, street, report_text, reason):
    """An agent failed: save the report as a 'review' ticket so a human sees it."""
    result["fallbacks"].append(reason)
    result["department"] = department_for_category("other")
    result["ticket_id"] = save_ticket(
        "other", street, report_text, None, result["department"], "review"
    )
    result["outcome"] = "manual_review"


def process_report(report_text, street, on_step=None, with_reply=True):
    """Run one citizen report through all agents and return what happened."""
    start = time.time()

    def step(name, info):
        """Tell the UI (if there is one) that a step is finished."""
        if on_step:
            on_step(name, info)

    result = {
        "report_text": report_text,
        "street": street,
        "outcome": None,  # dispatched / duplicate / emergency / manual_review
        "category": None,
        "urgency": None,
        "ai_urgency": None,  # what the triage agent said, before the safety net
        "duplicate_of": None,
        "ticket_id": None,
        "department": None,
        "crew": None,
        "reply": None,
        "fallbacks": [],  # every time Python had to correct or replace the AI
        "tool_calls": [],  # every tool the agents called
        "seconds": None,
    }

    # --- 1. Intake agent ---
    try:
        intake, trace = intake_agent(report_text, street)
    except AgentError as e:
        _send_to_review(result, street, report_text, f"intake failed: {e}")
        step("manual_review", f"Ticket #{result['ticket_id']} sent to review")
        return _finish(result, start)
    result["tool_calls"] += trace  # intake has no tools, so this stays empty
    step("intake", intake)

    # --- 2. Triage agent ---
    try:
        triage, trace = triage_agent(intake)
    except AgentError as e:
        _send_to_review(result, street, report_text, f"triage failed: {e}")
        step("manual_review", f"Ticket #{result['ticket_id']} sent to review")
        return _finish(result, start)
    result["tool_calls"] += trace
    result["category"] = triage.category
    result["urgency"] = triage.urgency
    result["duplicate_of"] = triage.duplicate_of
    step("triage", triage)

    # --- 3. Safety net (plain Python rules, not AI) ---
    result["ai_urgency"] = triage.urgency
    keyword = find_emergency_keyword(report_text)
    if triage.urgency != "emergency" and keyword and intake.danger_mentioned:
        result["urgency"] = "emergency"
        result["fallbacks"].append(
            f"safety net: found '{keyword}', urgency {triage.urgency} -> emergency"
        )
    step("safety", {"keyword": keyword, "urgency": result["urgency"]})

    # --- 4. Emergency: a human takes over, no crew, no dispatch agent ---
    if result["urgency"] == "emergency":
        result["department"] = department_for_category(triage.category)
        result["ticket_id"] = save_ticket(
            triage.category,
            street,
            intake.problem,
            "emergency",
            result["department"],
            "escalated",
        )
        result["outcome"] = "emergency"
        step("emergency", f"Ticket #{result['ticket_id']} escalated to a human")
        return _finish(result, start)

        # --- 5. Duplicate check: Python confirms the AI's claim ---
    if triage.duplicate_of is not None:
        if confirm_duplicate(triage.duplicate_of, street, triage.category):
            result["outcome"] = "duplicate"
            step("duplicate", f"Already known as ticket #{triage.duplicate_of}")
            return _finish(result, start)
        result["duplicate_of"] = None  # the claim was wrong, so drop it
        result["fallbacks"].append(
            f"ignored duplicate claim #{triage.duplicate_of}: "
            "ticket is not open or street/category differ"
        )

    return _finish(result, start)


if __name__ == "__main__":
    from database import get_connection, reset_database

    reset_database()  # fresh city, so the new ticket is always #21

    def show(name, info):
        print(f"[{name}] {info}")

    result = process_report(
        "Deep hole in the asphalt on Ringstraße at the roundabout, my car tyre was damaged",
        "Ringstraße",
        on_step=show,
    )
    print("\noutcome:", result["outcome"], "| duplicate_of:", result["duplicate_of"])
    print("ticket_id:", result["ticket_id"], "| fallbacks:", result["fallbacks"])
