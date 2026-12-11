"""Pydantic AI validates a typed model result before resolving the lease."""

import json
from typing import Literal
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from review import decide, measure


class Verdict(BaseModel):
    decision: Literal["accept", "review"]


def run(batch):
    measured = measure(batch)
    model = TestModel(custom_output_args={"decision": decide(measured)["decision"]})
    agent = Agent(model, output_type=Verdict)
    return {**measured, "decision": agent.run_sync(json.dumps(batch)).output.decision}
