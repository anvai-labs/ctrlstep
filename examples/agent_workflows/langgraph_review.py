from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph
from review import Batch, decide, measure

graph = StateGraph(Batch)
graph.add_node("measure", RunnableLambda(measure))
graph.add_node("decide", RunnableLambda(decide))
graph.add_edge(START, "measure")
graph.add_edge("measure", "decide")
graph.add_edge("decide", END)
program = graph.compile()


def run(batch):
    return program.invoke(batch)
