# A shipment review in eleven runtimes

A shipment has four quantities: 10, 20, 20 and 30. Each activity measures the batch and returns a compact decision. A native receipt task joins the answers. Running the alternatives in parallel makes their boundaries observable in the same run. In an application you would usually deploy only the workers the job needs.

**Expected receipt from each worker:** `{"rows":4,"total":80,"decision":"accept","framework":"…"}`. The deterministic cases exercise real framework control flow. The model fixtures supply a known answer so this smoke can test SDK calls, serialization and workflow recovery independently of model quality. No inference key is required.

| Worker | What actually executes |
|---|---|
| [Victor](victor_review.py) | Typed graph from the adjacent Victor project. Compile, invoke, collect state. Tested with the local 0.35.0 checkout at fc1f822f4. |
| [LangGraph / LangChain](langgraph_review.py) | LangGraph 1.3.2 compiles two LangChain Core 1.9.4 RunnableLambda nodes and invokes them. |
| [CrewAI](crewai_review.py) | CrewAI 1.15.51 executes a typed Flow and passes the start method's output to a listener. |
| [Claude Agent SDK](claude_review.py) | Create and register a typed tool on an in-process MCP server. The smoke invokes its handler and checks the text block. A hosted Claude query is a separate execution path (below). |
| [OpenAI Agents SDK](openai_review.py) | Runner invokes a real OpenAI SDK client using a request-checking model transport fixture. |
| [Google Gemini](gemini_review.py) | The official Gen AI client sends a generateContent request to a local transport fixture and parses the returned candidate. |
| [AWS AgentCore](agentcore_review.py) | Signed boto3 calls upload a Python agent ZIP and shipment to S3, register the code with AgentCore, get/list the runtime and invoke its ARN three times. The installed AgentCore SDK also serves the same handler in a local HTTP test. |
| [Azure](azure_review.py) | AI Projects creates a prompt-agent version against a synthetic Foundry HTTP response. Genuine Blob, Queue and Table clients write, consume and read back a decision against a disposable Azurite container. |
| [DSPy](dspy_review.py) | A typed Signature and Predict module run through DummyLM. Prompt optimization is outside this smoke. |
| [AutoGen](autogen_review.py) | AssistantAgent performs a real AgentChat turn on ReplayChatCompletionClient. |
| [Pydantic AI](pydanticai_review.py) | Agent and TestModel run a typed output through Pydantic validation. |

### Run it

Build the service and native receipt worker. Use separate Python environments for Victor, LangGraph, CrewAI and the vendor SDK suite. The interpreter variables select the executable per worker. Each example imports its installed framework before acquiring the lease. For the full suite, install the official AWS Emulator (tested with 1.0.1172), Docker for Azurite, uv and an adjacent Victor checkout.

```sh
cargo build --locked --bins --examples
uv venv --python 3.12 /tmp/cs-langgraph
uv pip install --python /tmp/cs-langgraph/bin/python langgraph==1.3.2 langchain-core==1.9.4
uv venv --python 3.12 /tmp/cs-crewai
uv pip install --python /tmp/cs-crewai/bin/python crewai==1.15.51
uv venv --python 3.12 /tmp/cs-sdk
uv pip install --python /tmp/cs-sdk/bin/python -r examples/agent_workflows/requirements-sdk.txt

export VICTOR_PYTHON="$PWD/../victor/.venv/bin/python"
export LANGGRAPH_PYTHON=/tmp/cs-langgraph/bin/python
export CREWAI_PYTHON=/tmp/cs-crewai/bin/python
export SDK_PYTHON=/tmp/cs-sdk/bin/python
python3 scripts/agent_smoke.py
# If aws-emulator is outside PATH, export CTRLSTEP_AWS_EMULATOR=/path/to/aws-emulator.
python3 scripts/agent_smoke.py --all
```

The default runs Victor, LangGraph and CrewAI. Positional arguments select a subset, e.g. `python3 scripts/agent_smoke.py openai gemini dspy`. The AgentCore case requires the official aws-emulator binary on PATH or CTRLSTEP_AWS_EMULATOR pointing to it. Each run starts a new authenticated emulator on an ephemeral loopback port, trusts its generated CA, and uses its own credentials. The smoke exercises direct Python code deployment. Version 1.0.1172 executed the uploaded handler for positive, negative and empty batches. On this version an ECR container deployment registered successfully but invocation returned RuntimeClientError because the emulator does not launch that container. Older emulator builds can have different service coverage. [AWS Emulator setup](https://docs.aws.amazon.com/emulator/latest/userguide/getting-started-linux.html) · [AgentCore direct deployment, including packaging dependencies for AWS](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html)

Only the Azure case requires Docker. It starts the Azurite image on three random loopback ports with a generated development key, then stops that container. Set AZURITE_IMAGE to select a local image or digest. Set PG_BIN if PostgreSQL server tools are outside pg_config's bindir.

The driver submits a graph, launches one worker for each activity, starts the Rust join worker, and verifies every parent's receipt through HTTP. The worker renews its lease during inner execution. An expired worker can still finish an external action. A real agent that sends a message, updates a record or spends money must deduplicate the effect at its destination, keyed by (run ID, task ID). A remote session or thread ID should survive an attempt change.

### Provider-backed Claude example

The registered tool and its allowlist are in the Claude worker. A deployment with a configured Claude runtime can drive the same registration through the SDK agent loop:

```python
from claude_agent_sdk import ResultMessage, query
from claude_review import options

async def ask_claude():
    async for event in query(
        prompt="Use the shipment review tool on quantities [10, 20, 20, 30].",
        options=options,
    ):
        if isinstance(event, ResultMessage):
            return event.session_id, event.result
```

This path requires a configured Claude service and was reviewed separately from the local tool-handler smoke. Select a checkpoint or provider-side idempotency strategy before enabling any effectful agent tools. [Claude SDK](https://code.claude.com/docs/en/agent-sdk/overview)

### Inspecting an inner workflow

CtrlStep's DAG shows registered activities and the edges declared by the submitter. Select a node to inspect its output, attempts and events. Inner agent turns, tool traces and framework checkpoints belong to the inner framework. Include a compact provider trace or session reference in the result when operators need to follow it. [Workflow and framework comparison](../../docs/comparison.md)
