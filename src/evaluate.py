import os
from pathlib import Path

# The evaluation gets its own database. This MUST come before any import that
# uses database.py, because DB_PATH is read once at import time.
os.environ["CITY_DB"] = str(Path(__file__).resolve().parent.parent / "data" / "eval.db")

import pandas as pd  # noqa: E402
from baseline import classify  # noqa: E402
from database import DATA_DIR, PROJECT_ROOT, reset_database  # noqa: E402

RESULTS_DIR = PROJECT_ROOT / "results"

URGENCY_ORDER = ["low", "medium", "high", "emergency"]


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


if __name__ == "__main__":
    reports = load_reports()
    baseline = run_baseline(reports)

    RESULTS_DIR.mkdir(exist_ok=True)
    baseline.to_csv(
        RESULTS_DIR / "baseline_results.csv", index=False, encoding="utf-8-sig"
    )

    for name, value in compute_metrics(reports, baseline).items():
        print(f"{name:22} {value}")
