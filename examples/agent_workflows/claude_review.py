"""Claude Agent SDK tool boundary. The test calls the registered handler locally."""

import asyncio
import json
from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server, tool
from review import decide, measure


@tool(
    "review_shipment",
    "Review shipment quantities",
    {
        "type": "object",
        "properties": {"quantities": {"type": "array", "items": {"type": "integer"}}},
        "required": ["quantities"],
    },
)
async def review_shipment(args):
    return {"content": [{"type": "text", "text": json.dumps(decide(measure(args)))}]}


server = create_sdk_mcp_server("shipments", tools=[review_shipment])
options = ClaudeAgentOptions(
    mcp_servers={"shipments": server},
    tools=[],
    allowed_tools=["mcp__shipments__review_shipment"],
    max_turns=2,
)


def run(batch):
    response = asyncio.run(review_shipment.handler(batch))
    return json.loads(response["content"][0]["text"])
