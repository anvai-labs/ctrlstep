# CtrlStep • working-backwards press release and FAQ

**Draft announcement for the local developer preview.** A platform team can submit an entire data job, shut down the scheduler mid-run, and see exactly which steps still need work when it returns. CtrlStep gives the team a Rust engine, a worker protocol, and a PostgreSQL record of every accepted step. A developer can bring their own worker in any language that speaks JSON over HTTP.

Consider an engineer validating a daily shipment feed. She submits a workflow keyed by the shipment batch, fans out checks, and joins their results before publishing a receipt. If her client times out she repeats the same request. If a worker dies during a check, another worker can take its lease. She can inspect the sequence of attempts before deciding whether to submit corrected data under a new key.

Teams running the software themselves own the service, database and workers. Teams using CtrlStep Managed open the same run from AnvaiOps, using their existing tenant identity. An operator enrolls a dedicated engine and a pgdatalake managed table for each pilot tenant. A worker reads the object-backed dataset through SQL and returns a small receipt. Data stays in the tenant's repository.

## Customer FAQ

**What do I author?** A JSON DAG with a name, an application-supplied version, activity names, direct parents and bounded retry policy. Submit the graph and input together. Each run retains the exact submitted definition. Replaying a business process with new code means submitting a new key and explicitly selecting the corresponding versioned activity.

**What survives a crash?** Submission, dependencies, leases, attempt numbers, outputs, retry times and history live in PostgreSQL. An activity may execute again after a lost response. A payment, publication or message handler must deduplicate its own effect using the stable run and task IDs.

**Who can use it?** A self-hosted installation is one trusted administration domain. AnvaiOps exposes read and administrative operations per enrolled namespace. Dedicated database and worker credentials bound the pilot's blast radius.

**What does it cost?** The Apache-2.0 engine and SDK are self-hostable. The managed pilot exposes usage counters. AOU conversion, invoicing, support commitments and public rates need commercial approval before paid launch.

## Internal FAQ

**Why now?** Teams already have transactional databases, native data processing jobs and object-backed tables. A small coordinator lets them add recovery and auditability without moving payloads into the scheduler. The product bet is low operational overhead per durable step. Measure it end to end.

**What would invalidate the bet?** A measured queue bottleneck at a representative cluster size, poor tail latency after worker loss, or activity code that cannot make side effects idempotent. Capture SQL wait time and inspect plans before adding a broker. Decline irreversible activities without an effect-deduplication design.

**Scope of the comparison.** Airflow describes a dependency graph and a scheduler. Temporal offers durable workflows authored in code. This preview combines declarative dependencies and durable activity delivery. Workflow-language replay, cron calendars, signals, arbitrary code upload and backfill policy belong to later milestones. [Airflow architecture](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/overview.html) · [Temporal workflows](https://docs.temporal.io/workflows)
