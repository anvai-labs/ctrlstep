# Technical design and execution contract

## Components and data ownership

```mermaid
flowchart LR
    C[Client or Rust SDK] --> A[Axum HTTP service]
    W[Native activity workers] -->|claim / renew / resolve| A
    A -->|sqlx transaction pool| P[(PostgreSQL primary)]
    UI[AnvaiOps console] --> CP[Namespace grants and routing]
    CP -->|operator credential| A
    W -->|fixed SQL via separate data connection| L[pgdatalake managed TableAM]
    L --> IC[Iceberg REST catalog]
    L --> OB[(Object storage)]
```

Rust gives the coordinator and handlers compiled code, bounded buffers and asynchronous I/O on Tokio. PostgreSQL supplies the transactional ordering, conditional updates and durable clock required for recovery. A conventional heap and WAL hold the hot execution ledger. The pgdatalake table access method supplies object-backed analytical storage to the managed product. ProximaDB is an optional future read model. Neither the lake nor a search index participates in the queue transaction. [PostgreSQL locking clauses](https://www.postgresql.org/docs/current/sql-select.html#SQL-FOR-UPDATE-SHARE)

## Run and task lifecycle

```mermaid
stateDiagram-v2
    [*] --> blocked
    blocked --> ready: parents succeeded
    ready --> leased: due and activity matches
    leased --> leased: renew current lease
    leased --> ready: failure or timeout with attempts left
    leased --> succeeded: valid result
    leased --> failed: attempts exhausted
    blocked --> cancelled: run terminated
    ready --> cancelled: run terminated
    leased --> cancelled: run terminated
```

```mermaid
sequenceDiagram
    participant Client
    participant API
    participant PG
    participant Worker
    Client->>API: Submit graph and idempotency key
    API->>PG: Commit unique run, tasks and event
    API-->>Client: Stable run ID
    Worker->>API: Claim activity
    API->>PG: Lock a runnable run, increment attempt, assign token and expiry
    API-->>Worker: Input, parent outputs, task identity and token
    Worker->>Worker: Apply effect with stable run/task identity
    Worker->>API: Resolve token with outcome
    API->>PG: Fence token and expiry, advance dependencies, append events, commit
    Client->>API: Read run receipt
```

**Submission.** Reject missing parents, duplicate IDs or edges, self-dependencies, invalid bounds and cycles before persistence. The submitted semantic request is stored as JSONB. A unique key arbitrates simultaneous submissions. A versioned graph is copied into each run. Idempotency keys live as long as the run record.

**Dispatch.** Index ready tasks by activity and due time and expired leases by deadline. Serialize mutations of one run using its parent row. Workers can lock different runs concurrently using SKIP LOCKED. Claim commits before returning work. No database connection stays open during activity execution. All eligibility checks use database time. A periodic bounded reaper handles dead workers even when their activity has no pollers.

**Completion.** Require a running run, leased task, matching token and unexpired deadline. Lease renewal extends from database time. Completion and event writes commit together. Success releases children once all dependencies succeed. Last success closes the run. Failures retry after a configured fixed delay, or fail the run and invalidate all unfinished tasks. Cancellation follows the same fencing rule. HTTP reply loss after an accepted completion is reconciled by reading the run. A new token on redelivery protects state while external handlers deduplicate their own effects.

**Storage.** Runs hold UUID, unique key, original request, state and creation time. Tasks hold composite identity (run, task), activity, parent IDs, attempt count, retry policy, ready time, lease token/deadline, result and state. Events hold ordered IDs, DB timestamps, run, task and reason. Indexes support queue selection, per-run events and recent-run reads. The history maximum follows from the graph and retry limits. Renewal updates the deadline without growing history.

**Trust and boundaries.** Operator and worker credentials are distinct. The listener defaults to loopback. Terminate TLS at the private service ingress. Workers execute only application-registered activities. Run definitions never contain executable SQL, shell commands, credentials or storage endpoints in the managed lake activity. Enroll each commercial tenant to its own service, database and worker pool. The namespace is derived from its authenticated grant. Use immutable dataset batches for repeatable reads across retries and record the logical dataset identifier in the receipt.

## HTTP v1 and limits

| Method and path | Credential | Contract |
|---|---|---|
| GET /healthz | open | Probe service and database |
| POST /v1/runs | operator | Body contains key, name, version, tasks, input and optional delay_seconds. Return run ID, or 409 on key reuse with a different request. |
| GET /v1/runs | operator | Newest 50 run summaries |
| GET /v1/runs/{id} | operator | Request, task states, outputs and chronological events |
| POST /v1/runs/{id}/cancel | operator | Idempotent for cancelled runs. A completed or failed run returns conflict. |
| GET /v1/usage | operator | Cumulative runs, claimed attempts and successful tasks for this database |
| POST /v1/claim | worker | Activity name. Return lease or JSON null on an empty queue. |
| POST /v1/renew | worker | Run, task and token. Stale or expired lease returns 409. |
| POST /v1/resolve | worker | Lease identity and tagged outcome with output or error. Stale or expired lease returns 409. |

Use small JSON envelopes, up to 64 KiB per HTTP request, bounded activity output and bounded error messages. Reject unknown fields on command envelopes. Unknown runs yield 404. Wrong credentials yield 401. Schema or graph errors produce a 4xx. A storage failure produces 5xx. Clients may retry submission with the original key. Idle workers back off between polls.

## Verification and rollout

Start at a fresh database with one service replica. Submit a delayed diamond, race submitters and claimers, kill a worker, restart the server, resolve with an obsolete lease, exhaust retries and cancel a partially executed graph. Assert history and terminal state after each fault. Run a native benchmark separately from the recovery smoke. Measure cold startup separately from steady-state execution. Backup/restore, noisy-neighbor testing and long-haul failover qualify paid rollout. Schema version 1 is additive on an empty dedicated database. Stop writers and make a PostgreSQL backup before upgrading across later schema versions.

## Fixed-interval scheduling

An operator registers an immutable schedule with a workflow template and an interval in seconds. The template key identifies the schedule. The first tick is due one interval after registration. Identical registration is idempotent. A conflicting definition is rejected. Each tick locks a due schedule, creates the run and its tasks, and advances the cursor in one transaction. A second scheduler replica skips the locked row. The run key includes a reserved prefix, schedule UUID and scheduled epoch millisecond. Ordinary submitters cannot reserve these keys.

After downtime the scheduler coalesces overdue intervals to the most recent due slot. It maintains the original UTC interval grid. Pausing suppresses future starts and leaves existing runs active. Resuming starts a fresh interval from the database clock. The scheduler does not wait for the prior run to finish. Use explicit external business keys for backfills. Calendar cron, time zones and configurable catch-up policies remain roadmap items.

| Operator API | Result |
|---|---|
| POST /v1/schedules | Register template and every_seconds (1–2,592,000). Return stable schedule ID. |
| GET /v1/schedules | List the newest 50 schedules with next due time and pause state. |
| POST /v1/schedules/{id}/pause or /resume | Idempotent state transition. Missing ID returns 404. |

### Worker wire example

A claim request carries `{"activity":"receipt"}`. A non-empty response carries `run_id`, `task`, `token`, `attempt`, `input` and `parents` (a JSON object keyed by direct parent ID). Send the first three fields to renew the lease. Resolve with those fields and `"outcome":{"status":"success","output":42}` or `"outcome":{"status":"failure","error":"invalid manifest"}`. The default lease lasts 30 seconds. Set CTRLSTEP_LEASE_SECONDS to 1–3600 for a deployment. An idle poll returns HTTP 200 and JSON null. On a lease conflict discard the result and reconcile through the operator API if needed.

### Database recovery and upgrades

Keep fsync and synchronous commit enabled. Back up the dedicated ledger with pg_dump or physical PostgreSQL backups. Include the object repository's independent retention policy when runs reference external data. After restoring an older ledger, stop traffic to the previous primary and its workers, rotate both service credentials and reconcile external effects before allowing redelivery. Counters reflect the restored database. Restoring a ledger does not roll back activity side effects or Iceberg commits. The pilot does not have automatic cross-region failover.

See [shared execution contracts](execution.md) for completion, finite work and host scheduling boundaries.

## Build boundaries for embedded hosts (2026-12-21)

A finite dependency graph has no durable identity. A host losing its process
also loses the frontier. A scheduler that needs recovery persists its own
accepted results or submits a workflow to the service. Do not open a database
transaction per morsel.

| Consumer | Build contract | Storage owner |
| --- | --- | --- |
| Native graph or finite claims | `ctrlstep-graph` and the Rust standard library | Host |
| Rust HTTP client | `ctrlstep` with default features disabled | Remote service |
| Python extension | Graph and client in one wheel, server features disabled | Local host or remote service |
| Installed server and sample worker | Default `server` feature enables the binaries and SQLx | Service ledger and separately authorized activity data |

Keep the server feature enabled by default for existing Cargo installations.
Build embedded consumers separately from the server. Cargo can unify features
when another dependency in the same build enables the server. Check the
resolved graph for each consumer. The HTTP client still needs its transport
dependencies. Only the graph crate promises zero third-party dependencies.
