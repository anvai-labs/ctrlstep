from crewai.flow.flow import Flow, listen, start
from pydantic import BaseModel, Field
from review import decide, measure


class Shipment(BaseModel):
    quantities: list[int] = Field(default_factory=list)


class Review(Flow[Shipment]):
    @start()
    def measure_batch(self):
        return measure({"quantities": self.state.quantities})

    @listen(measure_batch)
    def decision(self, measured):
        return decide(measured)


def run(batch):
    return Review().kickoff(inputs=batch)
