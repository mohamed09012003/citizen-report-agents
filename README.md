# CityFix AI

A multi-agent AI system that turns free-text citizen reports (potholes, broken
streetlights, illegal dumping...) into prioritized repair tickets, assigns the right
department and the nearest free crew, and writes a reply to the citizen.
Emergencies always go to a human.

Course project: Smart Technology Applications, Hochschule Fresenius (WS 2026).
Domains: Smart Cities and AI Agents & Autonomous Systems.
Everything runs locally and for free: no API keys, no cloud.

## How it works

Four AI agents run on a local model (`qwen2.5:7b` via [Ollama](https://ollama.com)):

1. **Intake** understands the report.
2. **Triage** sets category and urgency and checks for duplicates.
3. **Dispatch** picks the department and the nearest free crew and creates the ticket.
4. **Reply** writes the message to the citizen.

The principle is **the AI proposes, Python verifies.** Plain Python rules handle the
safety net (emergency keywords), duplicate confirmation, the real ticket number,
fallbacks and the "call 112" line, so a wrong model answer cannot silently cause harm.

| Outcome | What happens |
|---|---|
| `dispatched` | New ticket, department and nearest free crew assigned |
| `duplicate` | An open ticket with the same street and category exists, no new ticket |
| `emergency` | Ticket saved as `escalated`, no crew, a human takes over, reply starts with "call 112" |
| `manual_review` | An agent failed, ticket saved as `review` for a human |

The "How it works" page of the demo shows the full diagram.

## Setup

Requirements: Python 3.11+, [Ollama](https://ollama.com) and about 5 GB of free disk
space. A GPU is optional: it is faster with one, but it also works without.

```powershell
git clone https://github.com/mohamed09012003/citizen-report-agents.git
cd smart_city
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
ollama pull qwen2.5:7b
```

On macOS or Linux, activate with `source .venv/bin/activate`.
Make sure Ollama is running (the desktop app, or `ollama serve`).

## Run the demo

Run all commands from the project root.

```powershell
streamlit run app.py
```

The simulated city (`data/city.db`) is created on the first start. Pages:

- **Report a problem**: send a report and watch the agents work step by step. Five demo
  reports are built in (normal, duplicate, emergency, German, vague).
- **Operator dashboard**: metrics, ticket map, emergency and review queues, "mark as fixed".
- **Evaluation results**: the table and charts below.
- **How it works**: the pipeline diagram.

The **Reset city** button in the sidebar restores the starting state.

## Run the evaluation

```powershell
python src/evaluate.py                 # all 60 reports, about 18 minutes, resumable
python src/evaluate.py --limit 5       # quick try
python src/evaluate.py --fresh         # start over
python src/evaluate.py --report-only   # rebuild tables and charts from saved results
```

The evaluation uses its own database (`data/eval.db`), so it never touches the demo
city. The database is reset before every report. Output goes to `results/`.

## Results (60 labeled reports)

| Metric | Keyword baseline | Agents |
|---|---|---|
| Category accuracy | 0.90 | 0.95 |
| Urgency accuracy | 0.55 | 0.55 |
| Urgency within one level | 0.97 | 1.00 |
| Routing accuracy | 0.90 | 0.95 |
| Duplicate precision / recall | 0.94 / 0.94 | 0.94 / 1.00 |
| Emergency precision / recall | 1.00 / 1.00 | 1.00 / 1.00 |

Agents only: manual review rate 0.0, fallback rate 0.017, 18.2 seconds per report
(without the reply step), emergency recall without the Python safety net 0.83.

![Baseline vs agents](results/comparison.png)

### Limitations

- The model collapses urgency toward "medium", so urgency accuracy is no better than the
  keyword baseline (0.55).
- The category difference is about 3 reports out of 60, which is within noise.
- The 7B model sometimes repeats tool calls, passes invalid values in tool arguments
  (the final output is always schema-validated) and replies in English to German reports.
- About 18 seconds per report on a laptop GPU (RTX 2060).
- The baseline uses the same emergency word list as the safety net, which favours it
  slightly in the emergency comparison.

The real value of the agents is the end-to-end handling (ticket, crew, escalation,
reply), not raw accuracy. Full details: [results/metrics.md](results/metrics.md).

## Project structure

```
data/      reports.csv (60 labeled reports), seed_tickets.csv, streets.csv,
           crews.csv, departments.csv, labeling_rules.md
src/       database.py  schemas.py  tools.py  agents.py
           pipeline.py  baseline.py  evaluate.py
app.py     Streamlit demo
results/   evaluation tables and charts (generated)
logs/      decisions.csv (generated, not in git)
```

## Tech stack

Python 3.11, Ollama (`qwen2.5:7b`, temperature 0), Pydantic, SQLite, pandas,
scikit-learn, matplotlib, Streamlit, folium.

