"""Request and response types. Published at /openapi.json."""

from enum import Enum

from pydantic import BaseModel, Field


class Label(str, Enum):
    """The sentiment of a text. Values are read in any case."""

    negative = "negative"
    neutral = "neutral"
    positive = "positive"

    @classmethod
    def _missing_(cls, value):
        return cls.__members__.get(value.strip(" \n.\"'*").lower()) if isinstance(value, str) else None


class Scores(BaseModel):
    """Probability of each label. 0 for a label that the model does not have."""

    negative: float = Field(0, ge=0, le=1)
    neutral: float = Field(0, ge=0, le=1)
    positive: float = Field(0, ge=0, le=1)


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=20000, description="Text to classify.")
    model: str | None = Field(None, description="Name of a text-eval or instruct model on the platform. Default: the application's.")


class Sentiment(BaseModel):
    label: Label
    scores: Scores | None = Field(description="Null for language models, which return a label only.")
    model: str
