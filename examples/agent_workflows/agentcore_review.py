"""Deploy and invoke a Python shipment agent using the official AWS Emulator."""

from io import BytesIO
import json
from pathlib import Path
import uuid
from zipfile import ZipFile

from starlette.testclient import TestClient

from agentcore_app import app
from aws_emulator import local_aws
from review import decide, measure


def run(batch):
    with local_aws() as aws:
        s3 = aws("s3")
        control = aws("bedrock-agentcore-control")
        runtime = aws("bedrock-agentcore")
        bucket = "ctrlstep-shipment-fixture"
        s3.create_bucket(Bucket=bucket)
        s3.put_object(Bucket=bucket, Key="batch.json", Body=json.dumps(batch).encode())
        archive = BytesIO()
        with ZipFile(archive, "w") as package:
            package.write(Path(__file__).with_name("agentcore_app.py"), "agent.py")
        s3.put_object(Bucket=bucket, Key="agent.zip", Body=archive.getvalue())
        record = control.create_agent_runtime(
            agentRuntimeName="shipment",
            roleArn="arn:aws:iam::123456789012:role/shipment-review",
            agentRuntimeArtifact={
                "codeConfiguration": {
                    "code": {"s3": {"bucket": bucket, "prefix": "agent.zip"}},
                    "runtime": "PYTHON_3_12",
                    "entryPoint": ["agent.py"],
                }
            },
            networkConfiguration={"networkMode": "PUBLIC"},
        )
        rid = record["agentRuntimeId"]
        arn = record["agentRuntimeArn"]
        assert control.get_agent_runtime(agentRuntimeId=rid)["agentRuntimeArn"] == arn
        assert any(
            r["agentRuntimeId"] == rid
            for r in control.list_agent_runtimes()["agentRuntimes"]
        )

        with s3.get_object(Bucket=bucket, Key="batch.json")["Body"] as stream:
            shipment = json.load(stream)
        # Edge cases also check that an emulator returning a canned receipt fails.
        with TestClient(app) as local:
            local.get("/ping").raise_for_status()
            for case in ({"quantities": []}, {"quantities": [-1, 20]}, shipment):
                expected = decide(measure(case))
                expected = {k: expected[k] for k in ("rows", "total", "decision")}
                local_result = local.post("/invocations", json=case)
                local_result.raise_for_status()
                assert local_result.json() == expected
                response = runtime.invoke_agent_runtime(
                    agentRuntimeArn=arn,
                    runtimeSessionId=str(uuid.uuid4()),
                    contentType="application/json",
                    accept="application/json",
                    payload=json.dumps(case).encode(),
                )
                with response["response"] as body:
                    receipt = json.load(body)
                if receipt != expected:
                    raise RuntimeError("unexpected receipt from emulated AgentCore")
        print(
            "AWS Emulator: signed S3, runtime registration and three AgentCore invocations passed",
            flush=True,
        )
        return receipt
