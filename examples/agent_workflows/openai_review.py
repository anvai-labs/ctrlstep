"""Real Agents SDK runner and OpenAI client with a model response fixture."""

import asyncio
import json
import httpx2 as httpx
from agents import Agent, Runner, RunConfig, OpenAIChatCompletionsModel
from openai import AsyncOpenAI
from review import decide, measure


async def review(batch):
    measured = measure(batch)
    verdict = decide(measured)["decision"]

    def reply(request):
        assert request.url.path.endswith("/chat/completions")
        assert json.loads(request.content)["messages"][-1]["content"]
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-fixture",
                "object": "chat.completion",
                "created": 1,
                "model": "shipment-fixture",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": verdict},
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as transport:
        client = AsyncOpenAI(
            api_key="fixture",
            base_url="https://fixture.invalid/v1",
            http_client=transport,
        )
        agent = Agent(
            name="Shipment reviewer",
            instructions="Return accept or review.",
            model=OpenAIChatCompletionsModel(
                model="shipment-fixture", openai_client=client
            ),
        )
        result = await Runner.run(
            agent,
            json.dumps(batch),
            max_turns=1,
            run_config=RunConfig(tracing_disabled=True),
        )
        return {**measured, "decision": result.final_output}


def run(batch):
    return asyncio.run(review(batch))
