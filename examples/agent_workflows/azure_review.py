"""Persist a Foundry agent definition and batch receipt in local Azurite."""

import json
import os
import uuid
import time
import responses
from azure.ai.projects import AIProjectClient
from azure.core.credentials import AccessToken
from azure.ai.projects.models import PromptAgentDefinition
from azure.storage.blob import BlobServiceClient
from azure.storage.queue import QueueServiceClient
from azure.data.tables import TableServiceClient
from review import decide, measure


def registered_definition(definition):
    """Exercise Foundry serialization against a synthetic control-plane response."""

    class FixtureCredential:
        def get_token(self, *scopes, **kwargs):
            return AccessToken("fixture", int(time.time()) + 3600)

    endpoint = "https://fixture.invalid/api/projects/shipment"

    def create(request):
        posted = json.loads(request.body)["definition"]
        assert posted == definition.as_dict()
        result = {
            "id": "shipment:1",
            "name": "shipment",
            "version": "1",
            "object": "agent.version",
            "created_at": 1,
            "definition": posted,
            "metadata": {},
        }
        return 200, {"Content-Type": "application/json"}, json.dumps(result)

    with responses.RequestsMock() as transport:
        transport.add_callback(
            "POST", endpoint + "/agents/shipment/versions", callback=create
        )
        with AIProjectClient(
            endpoint=endpoint, credential=FixtureCredential()
        ) as client:
            version = client.agents.create_version(
                agent_name="shipment", definition=definition
            )
            return version.definition.as_dict()


def run(batch):
    # The smoke creates all three loopback endpoints with a per-run development key.
    conn = os.environ["CTRLSTEP_AZURITE_CONNECTION"]
    definition = PromptAgentDefinition(
        model="shipment-fixture", instructions="Review shipment quantities."
    )
    registered = registered_definition(definition)
    name = "cs" + uuid.uuid4().hex
    with BlobServiceClient.from_connection_string(
        conn, api_version="2023-11-03"
    ) as blobs, QueueServiceClient.from_connection_string(
        conn, api_version="2023-11-03"
    ) as queues, TableServiceClient.from_connection_string(
        conn
    ) as tables:
        bucket = blobs.create_container(name)
        queue = queues.create_queue(name)
        table = tables.create_table(name)
        try:
            bucket.upload_blob(
                "batch.json",
                json.dumps({"agent": registered, "batch": batch}),
            )
            queue.send_message("batch.json")
            message = next(iter(queue.receive_messages(messages_per_page=1)))
            obj = json.loads(bucket.download_blob(message.content).readall())
            result = decide(measure(obj["batch"]))
            table.create_entity(
                {
                    "PartitionKey": "shipments",
                    "RowKey": name,
                    "Decision": result["decision"],
                }
            )
            saved = table.get_entity("shipments", name)
            queue.delete_message(message)
            return {**result, "decision": saved["Decision"]}
        finally:
            tables.delete_table(name)
            queues.delete_queue(name)
            blobs.delete_container(name)
