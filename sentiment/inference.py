"""Model types that classify sentiment. Used by main.py and evals/evaluate.py.

Each type defines the request for a text, and reads the model's output as
a Sentiment. Output that is not a Sentiment raises ValidationError or
ValueError.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from schema import Label, Scores, Sentiment

PROMPT = """Classify the sentiment of the user's text.
Reply with one word: negative, neutral or positive."""


class TextEval(BaseModel):
    """A classifier with sentiment labels."""

    type: Literal["text-eval"]
    name: str

    def request(self, text: str) -> dict[str, Any]:
        return {"text": text}

    def read(self, result: dict[str, Any]) -> Sentiment:
        scores = {Label(score["label"]): score["score"] for score in result["scores"]}
        return Sentiment(
            label=max(scores, key=lambda label: scores[label]),
            scores=Scores(**{label.value: score for label, score in scores.items()}),
            model=self.name,
        )


class Instruct(BaseModel):
    """A language model, asked for one word."""

    type: Literal["instruct"]
    name: str

    def request(self, text: str) -> dict[str, Any]:
        return {
            "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": text}],
            "max_tokens": 10,
            "top_k": 1,             # the most probable token: repeatable
            "chat_template_kwargs": {"enable_thinking": False},
        }

    def read(self, result: dict[str, Any]) -> Sentiment:
        return Sentiment(label=Label(result["choices"][0]["content"]), scores=None, model=self.name)


Classifier = Annotated[TextEval | Instruct, Field(discriminator="type")]
read_classifier = TypeAdapter(Classifier).validate_python
