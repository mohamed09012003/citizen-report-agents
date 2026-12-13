import re
from database import department_for_category, get_connection

# Keyword groups, checked in this order: the first group that matches wins
CATEGORY_KEYWORDS = {
    "pothole": [
        "pothole",
        "hole",
        "crack",
        "asphalt",
        "road surface",
        "schlagloch",
        "loch",
        "risse",
    ],
    "streetlight": [
        "streetlight",
        "street light",
        "lamp",
        "light",
        "dark",
        "laterne",
        "straßenlaterne",
        "lampe",
        "licht",
        "dunkel",
    ],
    "garbage": [
        "garbage",
        "trash",
        "litter",
        "rubbish",
        "waste",
        "dump",
        "bins",
        "müll",
        "sperrmüll",
        "abfall",
        "tonnen",
    ],
    "graffiti": ["graffiti", "spray", "sticker", "tags", "schmiererei"],
    "fallen_tree": ["tree", "branch", "baum", "bäume", "äste", "zweig"],
    "water_leak": [
        "leak",
        "pipe",
        "burst",
        "hydrant",
        "water",
        "flood",
        "wasser",
        "rohr",
        "leck",
    ],
    "noise": [
        "noise",
        "loud",
        "music",
        "party",
        "alarm",
        "barking",
        "lärm",
        "laut",
        "musik",
        "bellt",
    ],
}


def _contains(text, keywords):
    """True if the text has a word that starts with one of the keywords."""
    return any(re.search(r"\b" + re.escape(k), text) for k in keywords)


def classify_category(text):
    """Return the first category whose keywords appear in the text, else 'other'."""
    text = text.lower()
    for category, keywords in CATEGORY_KEYWORDS.items():
        if _contains(text, keywords):
            return category
    return "other"


EMERGENCY_WORDS = [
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
    "gasgeruch",
    "eingestürzt",
]
HIGH_WORDS = [
    "danger",
    "accident",
    "injur",
    "almost fell",
    "blocked",
    "blocking",
    "unsafe",
    "damaged",
    "swerve",
    "gefahr",
    "gefährlich",
    "unfall",
    "verletzt",
    "blockiert",
]
LOW_WORDS = [
    "small",
    "minor",
    "slight",
    "not urgent",
    "cosmetic",
    "flicker",
    "question",
    "kleine",
    "nicht dringend",
    "frage",
]


def classify_urgency(text):
    """Emergency words first, then high, then low; otherwise medium."""
    text = text.lower()
    if _contains(text, EMERGENCY_WORDS):
        return "emergency"
    if _contains(text, HIGH_WORDS):
        return "high"
    if _contains(text, LOW_WORDS):
        return "low"
    return "medium"


def find_duplicate(street, category):
    """Ticket ID of an open ticket with the same street and category, or None."""
    conn = get_connection()
    row = conn.execute(
        """SELECT ticket_id FROM tickets
           WHERE LOWER(street) = LOWER(?) AND category = ? AND status = 'open'
           ORDER BY ticket_id LIMIT 1""",
        (street, category),
    ).fetchone()
    conn.close()
    return row["ticket_id"] if row else None


def classify(text, street):
    """The whole baseline: keyword rules plus one SQL lookup. No AI."""
    category = classify_category(text)
    return {
        "category": category,
        "urgency": classify_urgency(text),
        "department": department_for_category(category),
        "duplicate_of": find_duplicate(street, category),
    }


if __name__ == "__main__":
    samples = [
        "Huge pothole on Feldstraße",  # pothole
        "The lamp is flickering",  # streetlight
        "Bins are overflowing",  # garbage
        "Someone sprayed graffiti",  # graffiti
        "A tree fell on the road",  # fallen_tree
        "There is a leak near the street",  # water_leak ("street" must not give fallen_tree)
        "Loud music at night",  # noise
        "Müll liegt auf dem Eichenweg",  # garbage (German)
        "Something is wrong on my street",  # other
    ]
    for s in samples:
        print(f"{classify_category(s):12} <- {s}")

    print()
    for s in [
        "Strong smell of gas near the school",  # emergency
        "Funken aus dem Kabel an der Laterne",  # emergency (German)
        "A cyclist almost fell into the pothole",  # high
        "Small crack in the road, not urgent",  # low
        "The street lamp does not work",  # medium
    ]:
        print(f"{classify_urgency(s):10} <- {s}")

    from database import reset_database

    reset_database()
    print()
    print(
        classify(
            "Deep hole in the asphalt on Ringstraße at the roundabout, my car tyre was damaged",
            "Ringstraße",
        )
    )
    print(classify("Strong smell of gas near the school", "Schulstraße"))
