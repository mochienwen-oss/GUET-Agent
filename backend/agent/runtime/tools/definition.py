"""Tool definition shared by model schemas and runtime validation."""
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_schema: type[BaseModel]
    handler: Callable | None  # None: supplied by the scoped application at execution time.
    needs_context: bool = False
    effect: str = 'read_public'
    required_capability: str | None = None
    timeout_seconds: float = 30.0

    def schema(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": self.args_schema.model_json_schema()}}
