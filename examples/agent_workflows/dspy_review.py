"""A DSPy prediction module using a deterministic LM fixture."""

import dspy
from dspy.utils import DummyLM
from review import decide, measure


class ShipmentDecision(dspy.Signature):
    """Decide whether measured quantities can be accepted."""

    quantities: list[int] = dspy.InputField()
    decision: str = dspy.OutputField()


def run(batch):
    measured = measure(batch)
    with dspy.context(lm=DummyLM([{"decision": decide(measured)["decision"]}])):
        result = dspy.Predict(ShipmentDecision)(quantities=measured["quantities"])
    return {**measured, "decision": result.decision}
