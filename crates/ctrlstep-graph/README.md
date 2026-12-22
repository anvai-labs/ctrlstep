# ctrlstep-graph

Validate a directed acyclic graph and track completion barriers in memory.
The library uses only the Rust standard library.

```toml
[dependencies]
ctrlstep-graph = "0.0.1"
```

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
