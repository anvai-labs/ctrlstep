# Workflow identity

| Resource | Identity | When it changes |
|---|---|---|
| Submitted workflow definition | Application name + version and the embedded graph | Publish a new application version when behavior changes. Each run records its exact request. Name/version alone is descriptive in v1, without a global registry enforcing uniqueness. |
| Business submission | Caller-supplied idempotency key within an engine | New business operation or deliberate rerun. A duplicate key with a different request gets 409. |
| Run and schedule | UUIDv7, stored in a PostgreSQL uuid column and formatted as a canonical UUID in the API | Generated once on acceptance. Concurrent duplicate submissions return the winning ID. |
| Task instance | Run UUID + author-defined node ID | Stable across redelivery; two occurrences in different runs are distinct. |
| Attempt | Task instance + monotonically increasing attempt number | Each new claim increments it. Renewal preserves it. |
| Lease | Random UUIDv4 token | New claim, including redelivery. Completion checks the database deadline and current token. |
| History | Database-allocated event sequence number scoped on read by run | Every durable transition. Gaps are valid. |

UUIDv7 places a Unix millisecond timestamp in its high 48 bits. Independent generators still need entropy or a counter within each millisecond. The clock is a hint for locality. Use the database clock for eligibility, the event sequence for within-run ordering, and tenant grants for authorization. A run ID may reveal approximate creation time. [RFC 9562 §5.7](https://www.rfc-editor.org/rfc/rfc9562.html#section-5.7)

Base62 changes the presentation. Encoding all 128 bits takes up to 22 characters. A future short-link format would need a fixed width, a specified alphabet, case-sensitive handling and round-trip tests. A timestamp prefix alone gives concurrent submissions the same prefix and cannot identify a task across retries. The current API uses one UUID representation.
