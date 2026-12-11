"""AgentChat conversation over AutoGen's own replay model client."""

import asyncio
import json
from autogen_agentchat.agents import AssistantAgent
from autogen_ext.models.replay import ReplayChatCompletionClient
from review import decide, measure


async def review(batch):
    measured = measure(batch)
    model = ReplayChatCompletionClient([decide(measured)["decision"]])
    try:
        agent = AssistantAgent("shipment_reviewer", model_client=model)
        result = await agent.run(task=json.dumps(batch))
        return {**measured, "decision": result.messages[-1].content}
    finally:
        await model.close()


def run(batch):
    return asyncio.run(review(batch))
