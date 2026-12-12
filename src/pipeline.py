import time
from agents import AgentError, intake_agent, triage_agent


def _finish(result, start):
    """Add the elapsed time to the result and return it."""
    result["seconds"] = round(time.time() - start, 1)
    return result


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
        result["fallbacks"].append(f"intake failed: {e}")
        result["outcome"] = "manual_review"
        return _finish(result, start)
    result["tool_calls"] += trace  # intake has no tools, so this stays empty
    step("intake", intake)

    # --- 2. Triage agent ---
    try:
        triage, trace = triage_agent(intake)
    except AgentError as e:
        result["fallbacks"].append(f"triage failed: {e}")
        result["outcome"] = "manual_review"
        return _finish(result, start)
    result["tool_calls"] += trace
    result["category"] = triage.category
    result["urgency"] = triage.urgency
    result["duplicate_of"] = triage.duplicate_of
    step("triage", triage)
    return _finish(result, start)


if __name__ == "__main__":

    def show(name, info):
        print(f"[{name}] {info}")

    result = process_report(
        "There's a huge pothole on Feldstraße right in front of the bakery. A cyclist almost fell!",
        "Feldstraße",
        on_step=show,
    )
    print("\noutcome:", result["outcome"], "| seconds:", result["seconds"])
