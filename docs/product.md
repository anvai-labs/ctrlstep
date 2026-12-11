# Vision, requirements and use cases

The objective is to make a recoverable data operation as easy to ship as a native worker. The unit of success is one accepted business request reaching an inspectable terminal state even if its submitter or a worker disappears.

| Journey | Trigger and actor | Observable acceptance condition |
|---|---|---|
| Batch validation | Data engineer submits a graph for a batch | Independent roots can be in flight together. The join sees each direct parent's output exactly once in its input. |
| Safe resubmission | Producer retries a timed-out POST | Same key and equivalent request return the original run. A changed request returns conflict. |
| Deferred work | Operator submits a one-shot delay | Root leases become available after database time crosses the deadline, including across restart. A cron service can submit one key per time window. |
| Recovery | Worker dies after taking a lease | The lease expires, the attempt budget is enforced, a stale completion gets a conflict and the run history records the reason. |
| Poison input | Activity reports repeated errors | Delayed retries stop at the configured maximum. Outstanding work is fenced and the run ends failed. |
| Operator intervention | Admin cancels active work | No new work can start. In-flight results cannot resurrect the run. Repeating cancel is safe. External effects already performed remain the handler's responsibility. |
| Inspect and reconcile | Developer requests recent runs and one run | Bounded recent list, immutable request, task attempts, outputs and ordered events provide a receipt. Durable counters reconcile submissions and attempts. |
| Managed lake check | Tenant admin submits a managed-data check | A native worker reads the tenant's registered managed Iceberg relation via pgdatalake. A downstream task consumes the count. No catalog or object credential enters workflow JSON. |
| Managed oversight | Namespace reader opens run console | Reader can list and inspect. Admin can submit and cancel. Unprovisioned tenants have no engine access. |
| Capacity planning | Operator runs a release-build benchmark | Report submission-to-terminal wall time and throughput for a named payload, worker concurrency and durability mode. Keep local measurements scoped to that host. |

### Operational envelope

One cluster serves one trust domain, with multiple HTTP replicas and workers sharing one primary. A run contains 1–64 tasks and at most 8 attempts per task. Identifiers use short ASCII letters, digits, underscores or hyphens. Queue-specific workers declare their activity on claim. Outputs should carry aggregates or references to large data. A database backup covers the execution ledger. Retain corresponding lake snapshots for the audit interval.

### Milestones

| Milestone | Dependencies | Exit evidence |
|---|---|---|
| M0 contract | Customer journeys and storage decision | Reviewable PR/FAQ, protocol, state model, failure table and managed pilot plan |
| M1 kernel | M0 | Red then green graph, lease, retry, fan-in, idempotency and cancellation tests on real PostgreSQL |
| M2 usable OSS | M1 | Native service, typed Rust client, executable worker example, HTTP restart smoke and release benchmark |
| M3 managed pilot | M2 protocol, AnvaiOps auth, pgdatalake fork and local object stack | Scoped management operations, console, durable attempt counters, actual managed table read across API and worker |
| M4 paid beta | Pilot load and cost evidence | Price per AOU approved, usage export reconcilable across billing periods, retention policy, coordinated backups and restore drills, support owner |
| M5 general availability | Paid beta incidents and capacity evidence | Qualified failover, quotas, online upgrades, recurring schedules and backfill, published latency envelope |

Defer ProximaDB indexing until an operator needs semantic search over archived receipts. A derived index consumes terminal events by stable event ID. A search outage can then delay discovery without changing execution state.

The M2 scheduler also covers a recurring batch at a fixed interval. Its acceptance test stops the server across multiple due times, checks that the latest slot runs once, then pauses and resumes the schedule. Calendar cron and historical backfill policy stay in M5.
