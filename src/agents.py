from schemas import DispatchResult, IntakeResult, ReplyResult, TriageResult
from tools import (
    create_ticket,
    find_similar_tickets,
    get_available_crews,
    get_categories,
)
import ollama
from pydantic import ValidationError


MODEL = "qwen2.5:7b"
OPTIONS = {"temperature": 0}  # same input -> same answer (repeatable evaluation)
MAX_TOOL_ROUNDS = 5  # safety limit so the agent cannot loop forever


class AgentError(Exception):
    """Raised when an agent fails to produce a valid answer."""


# ---------------------------------------------------------------------------
# 1. The agent loop (used by every agent)
# ---------------------------------------------------------------------------


def run_agent(system_prompt, user_message, output_model, tools=None):
    """Run one agent: let it use tools, then make it fill out its form.

    Returns:
        (result, trace): the validated form, and a list of the tool calls made
    """
    tools = tools or []
    available = {tool.__name__: tool for tool in tools}  # name -> function
    trace = []  # record of tool calls

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]

    # --- Phase 1: tool phase ---
    if tools:
        for _ in range(MAX_TOOL_ROUNDS):
            response = ollama.chat(
                model=MODEL, messages=messages, tools=tools, options=OPTIONS
            )
            messages.append(response.message)

            if not response.message.tool_calls:  # the AI is done with tools
                break

            for call in response.message.tool_calls:
                name = call.function.name
                args = call.function.arguments
                if name in available:
                    try:
                        result = available[name](**args)
                    except TypeError as e:  # wrong or missing arguments
                        result = f"Error calling {name}: {e}"
                else:
                    result = f"Unknown tool '{name}'. Available tools: {', '.join(available)}."

                trace.append({"tool": name, "args": args, "result": result})
                messages.append({"role": "tool", "content": result, "tool_name": name})

    # --- Phase 2: form phase ---
    messages.append(
        {
            "role": "user",
            "content": "Now give your final answer as JSON in the required format.",
        }
    )
    response = ollama.chat(
        model=MODEL,
        messages=messages,
        format=output_model.model_json_schema(),
        options=OPTIONS,
    )
    try:
        result = output_model.model_validate_json(response.message.content)
    except ValidationError as e:
        error = AgentError(f"Invalid answer from agent: {e}")
        error.trace = trace  # the tools may already have done real work
        raise error from e

    return result, trace


# ---------------------------------------------------------------------------
# 2. Instructions for each agent (the AI reads these)
# ---------------------------------------------------------------------------

INTAKE_PROMPT = """You read citizen reports sent to the city about problems in public spaces.
Extract the key information.

Rules:
- Reports may be informal, angry, misspelled or in German. Always write the summary in English.
- Copy the street name exactly as given after "Street:". Do not change its spelling.
- danger_mentioned is true only if the report describes a risk to people's safety or health,
  for example: someone was or could be injured, an accident, fire, gas smell, chemicals,
  exposed or sparking cables, flooding, a blocked road or sidewalk, broken glass.
- Annoyance, noise, dirt or ugliness alone is NOT danger.
"""

TRIAGE_PROMPT = """You classify citizen reports for the city's repair services.

Categories:
- pothole: holes, cracks or collapsed parts of roads
- streetlight: street lamps that are broken, dark, flickering or damaged
- garbage: litter, overflowing bins, illegal dumping
- graffiti: graffiti, tags, stickers, sprayed paint
- fallen_tree: fallen trees or branches, trees about to fall
- water_leak: leaks, burst pipes, water coming out of the ground, dripping hydrants
- noise: loud music, parties, construction noise, alarms, barking
- other: anything else (benches, playgrounds, signs, abandoned cars, gas smells, questions)

Urgency:
- emergency: immediate danger to life or health (gas smell, sparking cables, collapsed road,
  burst water main with flooding, chemical smell, tree with power line down)
- high: risk of injury, or a road, path or crossing blocked or unsafe
- medium: something does not work, but there is no direct risk
- low: cosmetic or minor problems, or questions

Steps:
1. Decide the category.
2. ALWAYS call find_similar_tickets with the street and the category to check for duplicates.
3. If the tool returns an open ticket, set duplicate_of to its ticket ID. Otherwise set it to null.
4. Decide the urgency.

Examples:
- "Huge pothole, a cyclist almost fell" -> pothole, high
- "One lamp is flickering" -> streetlight, low
- "Strong smell of gas near the school" -> other, emergency
- "Bins overflowing, rats everywhere" -> garbage, medium
"""

DISPATCH_PROMPT = """You dispatch repair work for the city. A report was already classified.
Create a ticket and assign the nearest free crew.

Steps:
1. Call get_categories to find the department responsible for the category.
2. Call get_available_crews with that department and the street.
3. Choose the first crew in the list (the nearest). If no crews are available, use an empty crew.
4. Call create_ticket exactly once with category, street, description, urgency, department and crew.
5. If create_ticket says "Ticket NOT created", read the problems, fix them and try again.

Only report what the tools really returned. Never invent a ticket number or a crew name.
"""

REPLY_PROMPT = """You write the reply to a citizen who reported a problem to the city.

Rules:
- Maximum 3 short sentences. Friendly and polite, no jargon.
- Reply in the same language as the citizen's report (English or German).
- Use ONLY the facts in the situation. Never invent ticket numbers, crew names or repair times.
- If a ticket was created, mention its number. If it is a duplicate, say the problem is
  already known and give the existing ticket number.
- If the situation says a human will review it, say so honestly. Do not promise a repair date.
- Reply in the language of the Report line: a German report gets a German reply, an English report gets an English reply.
"""
# ---------------------------------------------------------------------------
# 3. The agents
# ---------------------------------------------------------------------------


def intake_agent(report_text, street):
    """Understand the report: problem, street, danger. No tools."""
    message = f"Street: {street}\nReport: {report_text}"
    return run_agent(INTAKE_PROMPT, message, IntakeResult)


def triage_agent(intake):
    """Classify the report and check for duplicates."""
    message = (
        f"Problem: {intake.problem}\n"
        f"Street: {intake.street}\n"
        f"Danger mentioned: {intake.danger_mentioned}\n"
        f"Danger details: {intake.danger_details or 'none'}"
    )
    return run_agent(TRIAGE_PROMPT, message, TriageResult, tools=[find_similar_tickets])


def dispatch_agent(triage, intake):
    """Pick the department and nearest crew, then create the ticket."""
    message = (
        f"Category: {triage.category}\n"
        f"Urgency: {triage.urgency}\n"
        f"Street: {intake.street}\n"
        f"Description: {intake.problem}"
    )
    tools = [get_categories, get_available_crews, create_ticket]
    return run_agent(DISPATCH_PROMPT, message, DispatchResult, tools=tools)


def reply_agent(situation):
    """Write the message to the citizen. No tools: it only phrases facts from Python."""
    return run_agent(REPLY_PROMPT, situation, ReplyResult)


# ---------------------------------------------------------------------------
# Quick test on a few reports from the dataset
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import pandas as pd
    from database import DATA_DIR, reset_database

    reports = pd.read_csv(DATA_DIR / "reports.csv", encoding="utf-8-sig")
    test_ids = [1, 5, 9, 11, 21]  # normal, duplicate, emergency, low, duplicate

    for report_id in test_ids:
        row = reports[reports["id"] == report_id].iloc[0]
        reset_database()  # same starting city for every report

        print("=" * 70)
        print(f"Report {report_id}: {row['text']}")
        try:
            intake, _ = intake_agent(row["text"], row["street"])
            print(f"  Intake : {intake}")

            triage, trace = triage_agent(intake)
            print(f"  Triage : {triage}")
            print(f"  Tools  : {[t['tool'] for t in trace]}")

            if triage.duplicate_of is None:
                dispatch, trace = dispatch_agent(triage, intake)
                print(f"  Dispatch: {dispatch}")
                print(f"  Tools   : {[t['tool'] for t in trace]}")
                print(f"  Result  : {trace[-1]['result'] if trace else None}")
        except AgentError as e:
            print(f"  FAILED -> manual review: {e}")
            continue

        expected_dup = (
            None if pd.isna(row["duplicate_of"]) else int(row["duplicate_of"])
        )
        print(
            f"  Expected: {row['category']}, {row['urgency']}, duplicate_of={expected_dup}"
        )

    print("=" * 70)
    print("Reply agent test")
    situations = [
        "Report: Huge pothole on Feldstraße.\nOutcome: new ticket #21 created, crew Road Crew 2 assigned.",
        "Report: Loch in der Straße auf der Ringstraße.\nOutcome: duplicate, the problem is already known as ticket #7.",
        "Report: Strange smell near the school.\nOutcome: could not be classified automatically, a city employee will review it.",
    ]
    for s in situations:
        reply, _ = reply_agent(s)
        print(f"  {reply.message}\n")
