import asyncio
from victor.framework.graph import END, StateGraph
from review import Batch, decide, measure

graph = StateGraph(Batch)
graph.add_node("measure", measure)
graph.add_node("decide", decide)
graph.set_entry_point("measure")
graph.add_edge("measure", "decide")
graph.add_edge("decide", END)
program = graph.compile()


def run(batch):
    result = asyncio.run(program.invoke(batch))
    return result.state
