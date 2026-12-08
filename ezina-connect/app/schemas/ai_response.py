"""Structured response Claude must return (via a single forced tool).

Claude is used only for free text at the main menu of an approved farmer: it says what the farmer wants (intent)
and drafts a short answer. Python decides what happens; the registration flows never call Claude.
"""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.enums import Intent


class AIResponse(BaseModel):
    intent: Intent
    confidence: float = Field(ge=0, le=1, default=0.5)
    suggested_response: str = Field(
        "", description="A short, friendly answer (1-4 lines). Do not list menu options; the program adds buttons."
    )
    language: str = "en"

    @field_validator("confidence", "suggested_response", "language", mode="before")
    @classmethod
    def _nulls_to_defaults(cls, v, info):  # models sometimes send null for optional-looking fields
        if v is None:
            return {"confidence": 0.5, "suggested_response": "", "language": "en"}[info.field_name]
        return v


def _inline_refs(schema: dict) -> dict:
    """Resolve $ref/$defs so the tool input_schema is a plain self-contained JSON schema."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k not in ("$defs", "title")}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(schema)


def tool_input_schema() -> dict:
    schema = _inline_refs(AIResponse.model_json_schema())
    schema["required"] = ["intent", "suggested_response", "confidence", "language"]
    return schema
