"""Fixed demonstration prices in millionths of a US dollar."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

RATES = {"api_call": 1000, "fresh_input": 4, "cached_input": 1, "output": 12}
Count = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]


class Generation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_tokens: Count = 0
    cached_input_tokens: Count = 0
    output_tokens: Count = 0
    reasoning_tokens: Count = 0

    @model_validator(mode="after")
    def check_subsets(self):
        if self.cached_input_tokens > self.input_tokens:
            raise ValueError("Cached input exceeds total input")
        if self.reasoning_tokens > self.output_tokens:
            raise ValueError("Reasoning exceeds total output")
        return self

    @property
    def tokens(self):
        return self.input_tokens + self.output_tokens

    def cost(self):
        fresh = self.input_tokens - self.cached_input_tokens
        # Reasoning is already included in output and has the same price.
        return (RATES["api_call"] + fresh * RATES["fresh_input"]
                + self.cached_input_tokens * RATES["cached_input"]
                + self.output_tokens * RATES["output"])
