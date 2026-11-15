import ollama
from schemas import IntakeResult

report = "There's a huge pothole on Feldstraße right in front of the bakery. A cyclist almost fell this morning!!"

response = ollama.chat(
    model="qwen2.5:7b",
    messages=[
        {
            "role": "system",
            "content": "Extract the key information from a citizen's report to the city.",
        },
        {"role": "user", "content": f"Street: Feldstraße\nReport: {report}"},
    ],
    format=IntakeResult.model_json_schema(),  # force the AI to fill out this form
    options={"temperature": 0},  # same input → same answer (good for testing)
)

result = IntakeResult.model_validate_json(response.message.content)
print(result)
print("Danger mentioned?", result.danger_mentioned)
