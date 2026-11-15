from typing import Literal, Optional

from pydantic import BaseModel, Field

# The only values the AI is allowed to use
Category = Literal[
    "pothole",
    "streetlight",
    "garbage",
    "graffiti",
    "fallen_tree",
    "water_leak",
    "noise",
    "other",
]
Urgency = Literal["low", "medium", "high", "emergency"]


class IntakeResult(BaseModel):
    """What the Intake agent understood from the citizen's report."""

    problem: str = Field(
        description="Short summary of the problem in English, max 15 words"
    )
    street: str = Field(description="The street name, exactly as given with the report")
    danger_mentioned: bool = Field(
        description="True if the report mentions any risk to people"
    )
    danger_details: Optional[str] = Field(
        default=None, description="What the danger is, or null if there is none"
    )


class TriageResult(BaseModel):
    """The Triage agent's classification of the report."""

    category: Category = Field(description="The type of problem")
    urgency: Urgency = Field(description="How urgent the problem is")
    duplicate_of: Optional[int] = Field(
        default=None,
        description="Ticket ID of an existing open ticket for the same problem, or null",
    )
    reason: str = Field(description="One sentence explaining the decision")


class DispatchResult(BaseModel):
    """What the Dispatch agent did."""

    ticket_created: bool = Field(description="True if create_ticket succeeded")
    ticket_id: Optional[int] = Field(
        default=None, description="The new ticket number, or null"
    )
    department: Optional[str] = Field(
        default=None, description="The responsible department"
    )
    crew: Optional[str] = Field(
        default=None, description="The assigned crew, or null if none was free"
    )
    reason: str = Field(description="One sentence explaining the decision")


class ReplyResult(BaseModel):
    """The message sent back to the citizen."""

    message: str = Field(
        description="A short, friendly reply to the citizen, max 3 sentences"
    )


# ---------- Quick test ----------

if __name__ == "__main__":
    import json
    from pydantic import ValidationError

    # 1. A correct answer passes
    good = TriageResult.model_validate_json(
        '{"category": "pothole", "urgency": "high", "duplicate_of": null, "reason": "Cyclist almost fell"}'
    )
    print("Valid:", good)
    print("Category is:", good.category)

    # 2. A wrong answer is rejected
    try:
        TriageResult.model_validate_json(
            '{"category": "hole in road", "urgency": "urgent", "reason": "Big hole"}'
        )
    except ValidationError as e:
        print("\nRejected, as expected:")
        print(e)

    # 3. This is what Ollama receives (the "form" the AI must fill out)
    print("\nSchema sent to the AI:")
    print(json.dumps(TriageResult.model_json_schema(), indent=2))
