"""Google Gen AI SDK request construction and response parsing with local I/O."""

import json
import httpx2 as httpx
from google import genai
from google.genai import types
from review import decide, measure


def run(batch):
    measured = measure(batch)

    def reply(request):
        assert request.url.path.endswith(":generateContent")
        assert json.loads(request.content)["contents"]
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": decide(measured)["decision"]}],
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as transport:
        with genai.Client(
            api_key="fixture",
            vertexai=False,
            http_options=types.HttpOptions(
                base_url="https://fixture.invalid", httpx_client=transport
            ),
        ) as client:
            result = client.models.generate_content(
                model="gemini-fixture", contents="Review " + json.dumps(batch)
            )
            return {**measured, "decision": result.text}
