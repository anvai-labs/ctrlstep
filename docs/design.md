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
