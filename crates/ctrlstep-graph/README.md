# ctrlstep-graph

Validate a directed acyclic graph, track completion barriers and share
finite work across caller-owned workers. These APIs are independent.
The library uses only the Rust standard library.

```toml
[dependencies]
ctrlstep-graph = "=0.0.3"
```

## Dependency barriers

Each pair supplies a node ID and the IDs of all its prerequisites. The
position in the input slice is the node's index. A dependent may appear
before its prerequisites.

```rust
use ctrlstep_graph::Graph;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let graph = Graph::compile(&[
        ("report", vec!["east", "west"]),
        ("east", vec![]),
        ("west", vec![]),
    ])?;
    let mut run = graph.frontier();
    assert_eq!(run.ready(), [1, 2]);
    assert!(run.succeed(2)?.is_empty());
    assert_eq!(run.succeed(1)?, [0]);
    assert!(run.succeed(0)?.is_empty());
    assert!(run.ready().is_empty());
    Ok(())
}
```

Compile once and create a fresh frontier for each run. A call to `ready()`
lists every eligible unfinished node, including any already dispatched.
A successful `succeed(index)` returns just the nodes released by that
completion, in input order. Completing a blocked, unknown or finished
node leaves the frontier unchanged.

The caller bounds input size and owns dispatch, concurrency, retries,
persistence and cancellation. Accept a result for the current attempt
before calling `succeed`. Use these edges only when a dependent must wait
for each prerequisite to finish. Producers and consumers that need to run
together require separate coordination.

## Finite work

Create one `Morsels` cursor per attempt. Clones share the same sequence.
Grain limits the number of ordinals in each claim. Width bounds the
number of simultaneous claims, including those held by the caller.

```rust
use ctrlstep_graph::{Morsels, TryClaim};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input = [2, 3, 5, 7, 11];
    let work = Morsels::new(input.len(), 2, 1)?;
    let mut total = 0;
    while let TryClaim::Work(claim) = work.try_claim() {
        total += input[claim.range()].iter().sum::<i32>();
        claim.finish()?;
    }
    assert!(matches!(work.try_claim(), TryClaim::Drained));
    assert_eq!(total, 28);
    Ok(())
}
```

With several workers, `Busy` can mean every range has been assigned and
some results are still outstanding. Only `Drained` confirms that every
claim finished. Call `finish` after validating the whole range. Dropping
an unfinished claim cancels the attempt and subsequent finishes fail.
Discard partial results on cancellation. The caller supplies threads,
wakes blocked workers, joins them and budgets retained output separately.
