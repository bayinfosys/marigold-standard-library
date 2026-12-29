"""A stand-in for the platform's embedding models."""

import base64
import json

import httpx

# Each group is one direction in the stand-in model's vectors, so words
# in a group mean the same to it.
MEANINGS = [("contract", "agreement"), ("end", "termination"), ("dog", "hound"), ("invoice", "bill")]


CLIP = "openai/clip-vit-base-patch32"


def picture(of: str) -> str:
    """An image, to the stand-in model: it sees the words in the bytes."""
    return base64.b64encode(f"picture of {of}".encode()).decode()


class Platform:
    """Takes submissions and answers them on the second look. CLIP's
    vectors are longer than the other models', so that a mix-up fails."""

    def __init__(self):
        self.outputs = {}
        self.looked = set()
        self.refusing = None        # a model that will not answer
        self.submissions = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if request.method == "POST":
            if self.refusing and path.endswith(self.refusing):
                return httpx.Response(409, json={"message": "did not fit on GPU"})

            self.submissions += 1
            text = json.loads(request.content)["input"].lower()
            if "/image-embedding/" in path:
                text = base64.b64decode(json.loads(request.content)["input"]).decode()
            vector = [0.01] + [float(any(w in text for w in words)) for words in MEANINGS]
            vector += [0.0, 0.0] if path.endswith(CLIP) else []
            output = {"status": "complete", "result": {"embedding": vector}}
            if "poison" in text:
                output = {"status": "error", "result": {"error": "cannot embed this"}}
            self.outputs[f"/outputs/{self.submissions}"] = output
            return httpx.Response(200, headers={"location": f"/outputs/{self.submissions}"}, json={})

        if path not in self.looked:
            self.looked.add(path)
            return httpx.Response(202, json={"status": "queued"})
        return httpx.Response(200, json=self.outputs[path])
