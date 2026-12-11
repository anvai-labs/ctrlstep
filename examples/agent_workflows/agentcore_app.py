"""Shipment reviewer packaged for AgentCore direct code deployment."""

from bedrock_agentcore.runtime import BedrockAgentCoreApp

app = BedrockAgentCoreApp()


@app.entrypoint
def review_shipment(payload):
    quantities = payload["quantities"]
    return {
        "rows": len(quantities),
        "total": sum(quantities),
        "decision": "accept" if quantities and min(quantities) >= 0 else "review",
    }


if __name__ == "__main__":
    app.run()
