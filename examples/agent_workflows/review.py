"""Pure operations shared by three alternative workflow runtimes."""

from typing import TypedDict


class Batch(TypedDict, total=False):
    quantities: list[int]
    rows: int
    total: int
    decision: str


def measure(state: Batch) -> Batch:
    values = state["quantities"]
    if not isinstance(values, list) or not all(type(v) is int for v in values):
        raise ValueError("expected integer quantities")
    return {**state, "rows": len(values), "total": sum(values)}


def decide(state: Batch) -> Batch:
    valid = bool(state["rows"]) and all(v >= 0 for v in state["quantities"])
    return {**state, "decision": "accept" if valid else "review"}
