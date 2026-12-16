"""Structured output for the existing conversational intent fallback."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal[
        "ppt", "word", "markdown", "classroom", "schedule", "campus_alerts",
        "knowledge", "table_qa", "memory", "conversation", "clarify",
    ] = Field(description="The single best supported route for the latest user request.")
    question: str | None = Field(
        default=None, description="One short clarification question, only when intent is clarify; otherwise omit.")

    @field_validator("question", mode="before")
    @classmethod
    def missing_question_fallback(cls, value):
        # Preserve the old generic clarification when the optional question is unusable.
        return value if isinstance(value, str) else None


INTENT_JSON_SCHEMA = {
    "name": "chat_intent",
    "strict": True,
    "schema": IntentResult.model_json_schema(),
}
