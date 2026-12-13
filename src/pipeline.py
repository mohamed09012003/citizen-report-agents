import time
from datetime import datetime
import csv
import re
from agents import AgentError, dispatch_agent, intake_agent, reply_agent, triage_agent
from database import (
    PROJECT_ROOT,
    department_for_category,
    get_connection,
    get_ticket,
    save_ticket,
)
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


def template_reply(result):
    """A fixed reply for the citizen, used when the reply agent fails."""
    outcome = result["outcome"]
    if outcome == "dispatched":
        return (
            f"Thank you for your report. Ticket #{result['ticket_id']} was created "
            f"for the {result['category']} on {result['street']} and passed to "
            f"{result['department']}."
        )
    if outcome == "duplicate":
        return (
            f"Thank you for your report. This problem is already known as ticket "
            f"#{result['duplicate_of']}, so no new ticket was created."
        )
    if outcome == "emergency":
        return (
            f"Thank you for your report. Ticket #{result['ticket_id']} was escalated "
            "and a city employee will look at it urgently."
        )
    return (
        "Thank you for your report. A city employee will review it and get back to you."
    )


def describe_outcome(result):
    """The verified facts for the reply agent, as plain text."""
    outcome = result["outcome"]
    if outcome == "dispatched":
        crew = result["crew"] or "no crew is free yet, the ticket waits in the queue"
        return (
            f"new ticket #{result['ticket_id']} created for {result['category']} "
            f"on {result['street']}, assigned to: {crew}"
        )
    if outcome == "duplicate":
        return f"duplicate, the problem is already known as ticket #{result['duplicate_of']}"
    if outcome == "emergency":
        return (
            f"emergency, ticket #{result['ticket_id']} was escalated to a city employee "
            "who will handle it urgently. Do not promise a repair time"
        )
    return "could not be classified automatically, a city employee will review it"


def _add_reply(result, on_step=None):
    """Write the reply to the citizen: the AI first, the template if the AI fails."""
    situation = f"Report: {result['report_text']}\nOutcome: {describe_outcome(result)}"
    try:
        reply, _ = reply_agent(situation)
        text = reply.message
    except AgentError as e:
        result["fallbacks"].append(f"reply failed: {e}")
        text = template_reply(result)

    if result["outcome"] == "emergency":  # Python adds this, never the AI
        text = "If anyone is in immediate danger, call 112 now. " + text

    result["reply"] = text
    if on_step:
        on_step("reply", text)


LOG_FILE = PROJECT_ROOT / "logs" / "decisions.csv"


def log_decision(result):
    """Append one row per report to logs/decisions.csv."""
    LOG_FILE.parent.mkdir(exist_ok=True)
    is_new = not LOG_FILE.exists()
    with open(LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(
                [
                    "time",
                    "report",
                    "street",
                    "outcome",
                    "category",
                    "ai_urgency",
                    "urgency",
                    "duplicate_of",
                    "ticket_id",
                    "crew",
                    "seconds",
                    "fallbacks",
                ]
            )
        writer.writerow(
            [
                datetime.now().isoformat(timespec="seconds"),
                result["report_text"],
                result["street"],
                result["outcome"],
                result["category"],
                result["ai_urgency"],
                result["urgency"],
                result["duplicate_of"],
                result["ticket_id"],
                result["crew"],
                result["seconds"],
                " | ".join(result["fallbacks"]),
            ]
        )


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


def _process(report_text, street, on_step=None):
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
        result["duplicate_of"] = None  # emergencies skip the duplicate check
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


def process_report(report_text, street, on_step=None, with_reply=True, log=True):
    """Run one citizen report through all agents and return what happened."""
    start = time.time()
    result = _process(report_text, street, on_step)  # intake, triage, rules, dispatch
    if with_reply:
        _add_reply(result, on_step)
    _finish(result, start)  # seconds now include the reply
    if log:
        log_decision(result)
    return result


if __name__ == "__main__":
    from database import get_connection, reset_database

    reset_database()  # fresh city, so the new ticket is always #21

    def show(name, info):
        print(f"[{name}] {info}")

    demo = [
        (
            "There's a huge pothole on Feldstraße right in front of the bakery. A cyclist almost fell!",
            "Feldstraße",
        ),
        (
            "Deep hole in the asphalt on Ringstraße at the roundabout, my car tyre was damaged",
            "Ringstraße",
        ),
        (
            "Strong smell of gas near the school, and I can hear a hissing sound from the pipe.",
            "Schulstraße",
        ),
        (
            "Auf dem Eichenweg liegt seit Tagen Müll neben den Tonnen, es stinkt furchtbar.",
            "Eichenweg",
        ),
        ("Something is wrong on my street.", "Mühlenweg"),
    ]
    for text, street in demo:
        reset_database()  # same starting city for every report
        r = process_report(text, street)
        print(
            f"{street:12} -> {r['outcome']:13} {r['category']}/{r['urgency']} "
            f"ticket={r['ticket_id']} dup={r['duplicate_of']} crew={r['crew']}"
        )
        print(f"   reply: {r['reply']}")
