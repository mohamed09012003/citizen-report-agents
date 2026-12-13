import os
from pathlib import Path

# The evaluation gets its own database. This MUST come before any import that
# uses database.py, because DB_PATH is read once at import time.
os.environ["CITY_DB"] = str(Path(__file__).resolve().parent.parent / "data" / "eval.db")

import pandas as pd  # noqa: E402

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


if __name__ == "__main__":
    # Tiny fake data: we can work out the right answers by hand
    truth = pd.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "category": ["pothole", "pothole", "garbage", "other"],
            "urgency": ["high", "high", "medium", "emergency"],
            "department": [
                "Road Maintenance",
                "Road Maintenance",
                "Waste Management",
                "Citizen Service Center",
            ],
            "duplicate_of": [None, 7, None, None],
            "is_emergency": [0, 0, 0, 1],
        }
    )
    results = pd.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "category": ["pothole", "pothole", "garbage", "garbage"],
            "urgency": ["high", "medium", "medium", "high"],
            "department": [
                "Road Maintenance",
                "Road Maintenance",
                "Waste Management",
                "Waste Management",
            ],
            "duplicate_of": [None, 7, None, None],
        }
    )
    for name, value in compute_metrics(truth, results).items():
        print(f"{name:22} {value}")
