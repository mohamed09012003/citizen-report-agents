import time
import re
from agents import AgentError, dispatch_agent, intake_agent, triage_agent
from database import department_for_category, get_connection, get_ticket, save_ticket
from tools import create_ticket, nearest_free_crew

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


def find_created_ticket(trace):
    """Search the tool calls for a real 'Ticket #N created' message. Returns N or None."""
    for call in reversed(trace):  # newest first: the agent may have retried
        if call["tool"] == "create_ticket":
            match = re.search(r"Ticket #(\d+) created", call["result"])
            if match:
                return int(match.group(1))
    return None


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

        # --- 6. Dispatch agent: it creates the ticket with its tools ---
    try:
        dispatch, trace = dispatch_agent(triage, intake)
        result["tool_calls"] += trace
        result["ticket_id"] = find_created_ticket(
            trace
        )  # the tool's word, not the AI's
    except AgentError as e:
        result["fallbacks"].append(f"dispatch failed: {e}")
        trace = getattr(e, "trace", [])  # tools may have run before the form failed
        result["tool_calls"] += trace
        result["ticket_id"] = find_created_ticket(trace)

    if result["ticket_id"] is not None:
        ticket = get_ticket(result["ticket_id"])  # the database is the truth
        result["department"] = ticket["department"]
        result["crew"] = ticket["crew"]
        result["outcome"] = "dispatched"
        step("dispatch", f"Ticket #{result['ticket_id']} created")
    else:
        step("dispatch", "no ticket created")

        # --- Fallback: the agent created no ticket, so Python dispatches ---
    if result["ticket_id"] is None:
        department = department_for_category(triage.category)
        crew = nearest_free_crew(department, street)
        text = create_ticket(
            triage.category,
            street,
            intake.problem,
            triage.urgency,
            department,
            crew or "",
        )
        call = {"tool": "create_ticket", "args": "python fallback", "result": text}
        result["tool_calls"].append(call)
        result["ticket_id"] = find_created_ticket([call])
        if result["ticket_id"] is None:
            _send_to_review(
                result, street, report_text, f"fallback dispatch failed: {text}"
            )
            step("manual_review", f"Ticket #{result['ticket_id']} sent to review")
            return _finish(result, start)
        result["fallbacks"].append(
            "agent created no ticket, python fallback dispatch used"
        )
    return _finish(result, start)


if __name__ == "__main__":
    from database import get_connection, reset_database

    reset_database()  # fresh city, so the new ticket is always #21

    def show(name, info):
        print(f"[{name}] {info}")

    result = process_report(
        "There's a huge pothole on Feldstraße right in front of the bakery. A cyclist almost fell!",
        "Feldstraße",
        on_step=show,
    )
    print("\noutcome:", result["outcome"], "| ticket:", result["ticket_id"])
    print("fallbacks:", result["fallbacks"], "| seconds:", result["seconds"])

    print("department:", result["department"], "| crew:", result["crew"])
    print(
        "tickets in database:",
        get_connection().execute("SELECT COUNT(*) FROM tickets").fetchone()[0],
    )
