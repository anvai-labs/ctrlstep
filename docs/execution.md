# Shared execution contracts

Design, 2026-12-21. The 0.0.1 library offers immutable validated graphs
and a per-run frontier. The rest of this document specifies the next
increments. Each consumer can adopt just the contract it needs.

## Choose the unit before choosing the executor

```text
 declarative jobs       query stages           embedded action
        |                    |                       |
    host adapter       physical plan            authorization
        |                    |                       |
        +-----------+--------+-----------------------+
                    |
      +-------------+--------------------+
      |                                  |
  completion dependency            simultaneous streams
  graph + per-run frontier         reserve group before open
      |                                  |
  finite work                      blocking work
  claim a disjoint range           keep its worker until close
      |                                  |
      +-------------+--------------------+
                    |
    caller's CPU, I/O, memory and cancellation owners
```

A dependency describes **when a result is usable**. A morsel describes
**which work a consumer owns**. A permit describes **whether it can run
now**. Keep these decisions separate. A graph can have thousands of
ready nodes on a two-core host. A streaming join with two full producer
buffers needs a live consumer before either producer can finish.

## Ownership and dependency direction

* Keep graph validation, completion transitions and finite assignment in
  the standard-library-only Rust package. No callbacks, sockets, SQL,
  runtime dependency, implicit pool, global resources or CPU defaults.
  Share code at the decision boundary. Do not wrap every executor.
* The caller owns its threads, process model, queue, byte budget, retry
  policy, deadline, identity, durable store and result validation. A
  readiness event grants no capacity or authorization. Host policy can
  decline a plan before it opens any input.
* Adapters may expose bulk operations through existing bindings. Translate
  identifiers at the boundary. Avoid one FFI call per edge, row or task.
  Publish independently versioned packages. Require an exact registry
  pin and consumer conformance before broad adoption. A commercial
  controller can add fleet policy above the same public contracts.

| Host | Reusable decision | Host authority |
| --- | --- | --- |
| CtrlStep | Validate dependency names, duplicates and cycles before persistence | PostgreSQL transaction, lease, fenced completion, retry schedule and recovery |
| Query executor | Sealed build stages, disjoint finite CPU work | Join semantics, ordering, exchange, scheduler and complete input coverage |
| Embedded or database reader | Finite assignments over an already approved split list | Snapshot and grants, delete positions, object ranges, byte accounting, cancellation and worker lifecycle |
| Python workflow runtime | Explicit all-predecessor DAGs, compiled in one batch | YAML parsing, conditions, human approvals, callbacks, exceptions and checkpoints |

## Invariants and counterexamples

1. Compile once. Reject duplicate nodes or dependencies, unknown nodes
   and cycles. Keep stable input ordinals. Each attempt creates a fresh
   frontier. Initial ready nodes are ordered by input. Subsequent
   completion releases direct successors once, in input order. Inspecting
   ready work twice never reserves it. A single owner serializes state
   changes or uses its transactional equivalent.
2. A host accepts a result only for its active attempt, after validating
   coverage. Rejected, stale, cancelled, duplicate or incomplete results
   cannot release dependents. A worker that fails after claiming a range
   leaves a hole. Exhausted work does not prove success. Keep a failed
   attempt terminal and establish a new attempt before replay. For side
   effects, reconcile a durable receipt first.
3. A finite domain is the ordinal interval `[0, length)`. A positive
   grain bounds each nonempty half-open claim. Allow an empty domain.
   Concurrent claims from one cursor never overlap. In a successful run
   their union covers the domain. End arithmetic must also work at
   `usize::MAX`. Avoid preallocating a vector of ranges. A host maps
   ordinals to approved tasks and chooses grain from measured overhead,
   locality and cancellation latency. Preserve the order of each range.
   Completion order between workers is unspecified.
4. The host budgets its total participants once, including a computing
   leader. Never multiply process width by a full thread pool in each
   process. Use existing executors for finite work. A host waiting for
   a stream must reserve the entire simultaneously live group on real
   workers before accepting it, or choose a narrower safe plan. A
   semaphore in front of an oversubscribed queue cannot prove progress.
   Cancellation stops new admission, wakes waits and drains outstanding
   jobs before releasing resources. Never call an interpreter or backend
   API on an unregistered thread.
5. A control-flow edge may mean visit, branch, retry or wait for all
   parents. With A to B and C, B to D, C to E and E to D, breadth-first
   traversal can visit D before E. A dependency barrier must wait for E.
   Preserve existing traversal unless a caller explicitly selects static
   dependency semantics. Dynamic branches and loops remain host-owned.
   If native compilation is unavailable use the typed reference before
   dispatch. Never fall back by rerunning user code after dispatch.

## Delivery and evidence

| Increment | Required tests before adoption |
| --- | --- |
| Graph and frontier | All simple four-node directed graphs against an independent oracle, malformed inputs, wide fan-in, independent runs, blocked and repeated completions |
| Finite claims | Serial and concurrent coverage, last partial range, empty and maximum domains, zero grain refusal, skew and cancellation with incomplete coverage |
| Host dispatch | Group shortfall changes nothing, saturation before opening, worker loss and panic recovery, cancellation, draining and retained-byte accounting |
| Language adapter | Native versus reference traces including invalid topology, ordering and cancellation. Include a YAML example and a Python callback that must never be replayed |
| Release | Registry-only consumer, minimal dependency tree, host-specific ABI and packaging tests. Compare end-to-end elapsed time, throughput, tail stalls, CPU, memory and correctness on representative inputs before changing defaults |

For a handful of static lanes use a loop. For skewed finite work compare
a shared cursor to static stripes with the same CPU and memory budgets.
For a large durable workflow compare end-to-end submission to completion,
including database recovery. An isolated range benchmark cannot justify
replacing a query engine, workflow runtime or interpreter.

[Morsel-driven parallelism](https://db.in.tum.de/~leis/papers/morsels.pdf)
motivates late assignment of finite units. [Gang scheduling for dependent
tasks](https://arxiv.org/abs/2011.03196) motivates the separate progress
test for live inputs. Neither result implies a universal grain or width.

## Finite-work contract for the next library release

Start with one bounded ordinal cursor per attempt. Length is a count of
host-approved descriptors. Grain and width must be nonzero. Width counts
simultaneous claims, including one held by the caller. It does not
materialize threads, promise process-wide capacity or pay for output
buffers. Choose a separate admission owner for each independent resource
lifetime. Sharing a cursor across processes requires an external host
coordinator, never uncoordinated local copies.

```text
try_claim()   Work(range)   accepted by host -> finish -> return slot
                            abandon or unwind -> stop attempt
              Busy          capacity full or waiting for accepted claims
              Drained       all ordinals finished, none outstanding
              Cancelled     no more work can be accepted
```

The cursor serializes claims, acceptance and cancellation. It executes no
user code under the lock. Busy changes nothing. A failed host reservation
before claiming can be retried. If dispatch fails after claiming, dropping
the claim fails the attempt closed. Cancellation wins against any later
finish. A drained run stays drained. A forgotten claim can prevent drain.
The host must wake blocked consumers on failure, cap its own waits and
join workers before discarding their resources. A claim cannot certify
row counts, authorize input or own a retained Arrow buffer.

Use the same tests across scoped threads, an async service with a fixed
number of blocking workers and an embedded serial caller. Partitioning a
recorded stream requires explicit per-partition read authorization.
Until that contract exists, operate on already-independent work only.

### Local comparison

Run `cargo run --release -p ctrlstep-graph --example assignment`. The
CSV pairs four static striped lanes with three grains on the same finite
inputs and four host threads. Samples rotate the starting policy, include
startup and joining and check the serial checksum. The skew case places
every sixteenth slow item in one stripe on purpose. It demonstrates a
failure mode of static scheduling. Uniform workloads are the control.
Choose a host default only from a representative end-to-end comparison.

## Optional durable workflow provider

Use the service when work must survive the submitting process, run
across hosts or wait on durable retries. Give each operation one owner.

```text
Python or YAML -> registered activity names -> Rust Client -> CtrlStep
                                                  ^             |
                         terminal receipt <-------+             |
Victor worker -> claim -> local graph or handler -> resolve -----+
```

* Submit a versioned, idempotently keyed CtrlStep workflow using a
  submitter credential. Inspect and cancel by run ID. Keep the worker
  capability separate. Wrap the existing Rust Client for Python without
  a second HTTP implementation. Keep network waits off the Python event
  loop. The SDK must never expose credentials through exceptions or logs.
* A worker accepts only registered activity names. A durable task may
  represent an entire agent session. Keep conditional routes, tools,
  human approval, arbitrary user code and checkpoints local. Pass data
  or opaque references. Never serialize a Python function, raw credentials
  or untrusted executable text as activity definitions.
* Claim, renew and resolve through the server with the original lease.
  A handler sees input, accepted parent outputs and activity identity.
  Stop publication on lost ownership. Never retry a side effect because
  the response was lost. Reconcile before replay. The worker process
  must enforce application idempotency across server redelivery.
* Model a static set of registered activities as native dependencies only
  where every parent is mandatory. Otherwise run a whole local workflow
  as one activity. A local graph compile never implicitly submits a job.
  Do not run two durable schedulers for a single activity.
* Qualify a Python activity and the existing native receipt worker on a
  disposable database. Assert submission idempotency, parent visibility,
  failure refusal, cancellation and a clean re-open after restart. For
  embedded use, ensure ordinary imports and local workflows run without
  installing a service SDK.

### Embedded activity runner

A short-lived local request can use the same named activities and
workflow format as a service run. One Rust call validates the v1
workflow and moves its graph into an owned frontier. The process retains
the frontier for that invocation. Python awaits registered callbacks
with bounded concurrency and sends only accepted completions to Rust.
Release each successor on its last parent. An unrelated slow root cannot
delay it when capacity exists. Reuse the same handler with the worker
SDK. Give each callback a private input and direct parent outputs.
Do not expose lease tokens to handlers.

A local invocation provides no durable key deduplication, leases,
delayed start or recovery. Require explicit single attempts and zero
delay. Reject unsupported policy or unregistered activities before
launching any callback. A failure cancels and drains the rest, with no
replay. A retried request needing durability belongs on the service.
