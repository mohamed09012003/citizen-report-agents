import argparse
import os
from pathlib import Path

# The evaluation gets its own database. This MUST come before any import that
# uses database.py, because DB_PATH is read once at import time.
os.environ["CITY_DB"] = str(Path(__file__).resolve().parent.parent / "data" / "eval.db")

import pandas as pd  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")  # draw to files, no window
import matplotlib.pyplot as plt  # noqa: E402
from sklearn.metrics import confusion_matrix  # noqa: E402
from baseline import classify  # noqa: E402
from database import DATA_DIR, PROJECT_ROOT, reset_database, department_for_category  # noqa: E402
from pipeline import process_report  # noqa: E402

RESULTS_DIR = PROJECT_ROOT / "results"
AGENT_FILE = RESULTS_DIR / "agent_results.csv"
URGENCY_ORDER = ["low", "medium", "high", "emergency"]
CATEGORIES = [
    "pothole",
    "streetlight",
    "garbage",
    "graffiti",
    "fallen_tree",
    "water_leak",
    "noise",
    "other",
]


# Chart look: validated blue/orange pair, light surface, quiet grid
BASELINE_COLOR = "#257de0"
AGENT_COLOR = "#f47230"
INK = "#191919"
INK_SOFT = "#666666"
GRID = "#e7e7e7"
METRIC_LABELS = {
    "category_accuracy": "Category correct",
    "routing_accuracy": "Department correct",
    "urgency_accuracy": "Urgency exact",
    "urgency_within_one": "Urgency within 1 level",
    "duplicate_precision": "Duplicates: precision",
    "duplicate_recall": "Duplicates: recall",
    "emergency_precision": "Emergencies: precision",
    "emergency_recall": "Emergencies: recall",
}


def _ratio(part, total):
    """part / total, or 0.0 if there is nothing to divide by."""
    return round(part / total, 3) if total else 0.0


def compute_metrics(truth, results):
    """Compare one system's answers with the labels. Both tables have an 'id' column."""
    df = truth.merge(results, on="id", suffixes=("_true", "_pred"))

    level = {u: i for i, u in enumerate(URGENCY_ORDER)}
    gap = (df["urgency_true"].map(level) - df["urgency_pred"].map(level)).abs()

    # Duplicates: right = the AI named the correct ticket ID
    said_dup = df["duplicate_of_pred"].notna()
    is_dup = df["duplicate_of_true"].notna()
    right_dup = said_dup & is_dup & (df["duplicate_of_pred"] == df["duplicate_of_true"])

    # Emergencies
    said_em = df["urgency_pred"] == "emergency"
    is_em = df["is_emergency"] == 1
    caught = said_em & is_em

    return {
        "category_accuracy": round(
            (df["category_true"] == df["category_pred"]).mean(), 3
        ),
        "urgency_accuracy": round((df["urgency_true"] == df["urgency_pred"]).mean(), 3),
        "urgency_within_one": round((gap <= 1).mean(), 3),
        "routing_accuracy": round(
            (df["department_true"] == df["department_pred"]).mean(), 3
        ),
        "duplicate_precision": _ratio(right_dup.sum(), said_dup.sum()),
        "duplicate_recall": _ratio(right_dup.sum(), is_dup.sum()),
        "emergency_precision": _ratio(caught.sum(), said_em.sum()),
        "emergency_recall": _ratio(caught.sum(), is_em.sum()),
    }


def agent_extra_metrics(truth, agents):
    """Metrics that only exist for the agent system."""
    df = truth.merge(agents, on="id", suffixes=("_true", "_pred"))
    n = len(df)
    real_emergency = df["is_emergency"] == 1
    ai_caught = (df["ai_urgency"] == "emergency") & real_emergency
    return {
        "manual_review_rate": _ratio((df["outcome"] == "manual_review").sum(), n),
        "fallback_rate": _ratio((df["fallbacks"].fillna("") != "").sum(), n),
        "duplicate_check_used_rate": _ratio(df["used_duplicate_check"].sum(), n),
        "seconds_per_report": round(df["seconds"].mean(), 1),
        "emergency_recall_without_safety_net": _ratio(
            ai_caught.sum(), real_emergency.sum()
        ),
    }


def save_metrics(reports, baseline, agents):
    """Write the comparison table to results/metrics.csv and results/metrics.md."""
    base = compute_metrics(reports, baseline)
    ag = compute_metrics(reports, agents)
    rows = [{"metric": k, "baseline": base[k], "agents": ag[k]} for k in base]
    rows += [
        {"metric": k, "baseline": None, "agents": v}
        for k, v in agent_extra_metrics(reports, agents).items()
    ]
    table = pd.DataFrame(rows)
    table.to_csv(RESULTS_DIR / "metrics.csv", index=False, encoding="utf-8-sig")

    lines = [
        "# Evaluation results",
        "",
        f"{len(agents)} labeled reports. The baseline uses keyword rules, the agents use qwen2.5:7b.",
        "",
        "| Metric | Baseline | Agents |",
        "|---|---|---|",
    ]
    for _, r in table.iterrows():
        baseline_value = "-" if pd.isna(r["baseline"]) else r["baseline"]
        lines.append(f"| {r['metric']} | {baseline_value} | {r['agents']} |")
    (RESULTS_DIR / "metrics.md").write_text("\n".join(lines), encoding="utf-8")


def save_mistakes(reports, agents):
    """Write every report where the agents disagree with the label to a CSV."""
    df = reports.merge(agents, on="id", suffixes=("_true", "_pred"))

    same_duplicate = (df["duplicate_of_true"] == df["duplicate_of_pred"]) | (
        df["duplicate_of_true"].isna() & df["duplicate_of_pred"].isna()
    )
    wrong = pd.DataFrame(
        {
            "category": df["category_true"] != df["category_pred"],
            "urgency": df["urgency_true"] != df["urgency_pred"],
            "duplicate": ~same_duplicate,
        }
    )
    df["wrong_fields"] = wrong.apply(
        lambda row: ", ".join(row.index[row.values]), axis=1
    )

    mistakes = df[wrong.any(axis=1)]
    columns = [
        "id",
        "text",
        "street",
        "category_true",
        "category_pred",
        "urgency_true",
        "urgency_pred",
        "duplicate_of_true",
        "duplicate_of_pred",
        "outcome",
        "wrong_fields",
    ]
    mistakes[columns].to_csv(
        RESULTS_DIR / "agent_mistakes.csv", index=False, encoding="utf-8-sig"
    )
    return mistakes


def save_confusion(true_values, predicted_values, labels, title, filename):
    """Draw a confusion matrix (true label vs agent answer) and save it as a PNG."""
    grid = confusion_matrix(true_values, predicted_values, labels=labels)
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    ax.imshow(grid, cmap="Blues")
    ax.set_xticks(range(len(labels)), labels, rotation=45, ha="right")
    ax.set_yticks(range(len(labels)), labels)
    for i in range(len(labels)):
        for j in range(len(labels)):
            color = "white" if grid[i, j] > grid.max() / 2 else "black"
            ax.text(j, i, grid[i, j], ha="center", va="center", color=color)
    ax.set_xlabel("Agents said")
    ax.set_ylabel("True label")
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / filename, dpi=150)
    plt.close(fig)


def save_comparison(reports, baseline, agents):
    """Grouped bars: baseline vs agents on every shared metric."""
    base = compute_metrics(reports, baseline)
    agent = compute_metrics(reports, agents)
    keys = list(METRIC_LABELS)
    rows = range(len(keys))
    height = 0.36

    fig, ax = plt.subplots(figsize=(8, 5.8))
    for offset, scores, color, name in [
        (-height / 2, base, BASELINE_COLOR, "Keyword baseline"),
        (height / 2, agent, AGENT_COLOR, "Agents (qwen2.5:7b)"),
    ]:
        values = [scores[k] for k in keys]
        ax.barh(
            [i + offset for i in rows],
            values,
            height,
            color=color,
            edgecolor="white",
            linewidth=1.5,
            label=name,
            zorder=3,
        )
        for i, v in zip(rows, values):  # the value at the end of each bar
            ax.text(
                v + 0.012, i + offset, f"{v:.2f}", va="center", fontsize=8, color=INK
            )

    ax.set_yticks(list(rows), [METRIC_LABELS[k] for k in keys], color=INK)
    ax.invert_yaxis()  # first metric on top
    ax.set_xlim(0, 1.12)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.tick_params(axis="x", colors=INK_SOFT, labelsize=8)
    ax.tick_params(axis="y", length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
    for side in ["top", "right", "bottom"]:
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#c2c2c2")

    fig.text(
        0.02,
        0.965,
        "Keyword baseline vs agents",
        fontsize=13,
        fontweight="bold",
        color=INK,
        ha="left",
    )
    fig.text(
        0.02,
        0.925,
        f"{len(agents)} labeled reports. One report is worth "
        f"{100 / len(agents):.1f} points, so small gaps are noise.",
        fontsize=9,
        color=INK_SOFT,
        ha="left",
    )
    ax.legend(
        loc="lower center",
        bbox_to_anchor=(0.45, -0.13),
        ncol=2,
        frameon=False,
        fontsize=9,
        labelcolor=INK,
    )
    fig.tight_layout(rect=(0, 0.02, 1, 0.9))
    fig.savefig(RESULTS_DIR / "comparison.png", dpi=150, facecolor="white")
    plt.close(fig)


def load_reports():
    """The 60 labeled reports."""
    return pd.read_csv(DATA_DIR / "reports.csv", encoding="utf-8-sig")


def run_baseline(reports):
    """Run the keyword baseline on every report and return a results table."""
    rows = []
    for _, r in reports.iterrows():
        reset_database()  # every report sees only the 20 seed tickets
        rows.append({"id": r["id"], **classify(r["text"], r["street"])})
    return pd.DataFrame(rows)


def result_to_row(report_id, result):
    """Flatten the pipeline's result dict into one row of the results table."""
    category = result["category"]
    department = result["department"]
    if department is None and category:  # duplicates create no ticket, so derive it
        department = department_for_category(category)
    return {
        "id": report_id,
        "category": category,
        "urgency": result["urgency"],
        "ai_urgency": result["ai_urgency"],  # before the safety net
        "department": department,
        "duplicate_of": result["duplicate_of"],
        "outcome": result["outcome"],
        "ticket_id": result["ticket_id"],
        "fallbacks": " | ".join(result["fallbacks"]),
        "used_duplicate_check": any(
            call["tool"] == "find_similar_tickets" for call in result["tool_calls"]
        ),
        "seconds": result["seconds"],
    }


def run_agents_on_report(report):
    """Run the full agent pipeline on one labeled report (no reply, no log file)."""
    reset_database()  # every report sees only the 20 seed tickets
    result = process_report(
        report["text"], report["street"], with_reply=False, log=False
    )
    return result_to_row(report["id"], result)


def append_row(row):
    """Add one result row to the agent results file (creates it with a header)."""
    RESULTS_DIR.mkdir(exist_ok=True)
    pd.DataFrame([row]).to_csv(
        AGENT_FILE,
        mode="a",
        header=not AGENT_FILE.exists(),
        index=False,
        encoding="utf-8-sig",
    )


def finished_ids():
    """IDs of the reports that already have a result (for resuming)."""
    if not AGENT_FILE.exists():
        return set()
    return set(pd.read_csv(AGENT_FILE, encoding="utf-8-sig")["id"])


def run_agents(reports, limit=None):
    """Run the agents on every report that has no result yet."""
    todo = reports[~reports["id"].isin(finished_ids())]
    if limit:
        todo = todo.head(limit)
    for i, (_, report) in enumerate(todo.iterrows(), start=1):
        row = run_agents_on_report(report)
        append_row(row)  # saved immediately, so a crash loses nothing
        print(
            f"[{i}/{len(todo)}] report {row['id']}: {row['outcome']} "
            f"{row['category']}/{row['urgency']} ({row['seconds']}s)"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Compare the keyword baseline with the agents"
    )
    parser.add_argument("--limit", type=int, help="run at most this many new reports")
    parser.add_argument(
        "--fresh", action="store_true", help="delete old agent results first"
    )
    parser.add_argument(
        "--report-only", action="store_true", help="only compute the numbers"
    )
    args = parser.parse_args()

    reports = load_reports()

    baseline = run_baseline(reports)
    RESULTS_DIR.mkdir(exist_ok=True)
    baseline.to_csv(
        RESULTS_DIR / "baseline_results.csv", index=False, encoding="utf-8-sig"
    )

    if args.fresh and AGENT_FILE.exists():
        AGENT_FILE.unlink()
    if not args.report_only:
        run_agents(reports, args.limit)

    print("\nBaseline:")
    for name, value in compute_metrics(reports, baseline).items():
        print(f"  {name:22} {value}")

    if AGENT_FILE.exists():
        agents = pd.read_csv(AGENT_FILE, encoding="utf-8-sig")
        print(f"\nAgents ({len(agents)} reports):")
        for name, value in compute_metrics(reports, agents).items():
            print(f"  {name:22} {value}")
        print("\nAgent-only metrics:")
        for name, value in agent_extra_metrics(reports, agents).items():
            print(f"  {name:36} {value}")
        save_metrics(reports, baseline, agents)
        print("\nSaved results/metrics.csv and results/metrics.md")
        mistakes = save_mistakes(reports, agents)
        print(f"{len(mistakes)} reports with a mistake -> results/agent_mistakes.csv")

        both = reports.merge(agents, on="id", suffixes=("_true", "_pred"))
        save_confusion(
            both["urgency_true"],
            both["urgency_pred"],
            URGENCY_ORDER,
            "Urgency: agents vs labels",
            "confusion_urgency.png",
        )
        save_confusion(
            both["category_true"],
            both["category_pred"],
            CATEGORIES,
            "Category: agents vs labels",
            "confusion_category.png",
        )
        save_comparison(reports, baseline, agents)


if __name__ == "__main__":
    main()
