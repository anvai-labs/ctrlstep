use ctrlstep_graph::{Graph, GraphError, NotReady};

#[test]
fn rejects_malformed_nodes_and_edges() {
    for (nodes, error) in [
        (
            vec![(0, vec![]), (0, vec![])],
            GraphError::DuplicateNode { node: 1 },
        ),
        (
            vec![(0, vec![]), (1, vec![0, 2, 0]), (2, vec![])],
            GraphError::DuplicateDependency {
                node: 1,
                dependency: 2,
            },
        ),
        (
            vec![(1, vec![0])],
            GraphError::MissingDependency {
                node: 0,
                dependency: 0,
            },
        ),
        (vec![(0, vec![0])], GraphError::Cycle),
        (
            vec![(0, vec![]), (1, vec![0, 2]), (2, vec![1])],
            GraphError::Cycle,
        ),
    ] {
        assert_eq!(Graph::compile(&nodes).unwrap_err(), error);
    }
}

#[test]
fn each_run_releases_a_join_once_after_both_branches() {
    let graph = Graph::compile(&[
        ("join", vec!["a", "b"]),
        ("b", vec!["start"]),
        ("start", vec![]),
        ("a", vec!["start"]),
        ("other", vec![]),
    ])
    .unwrap();
    let mut run = graph.frontier();
    let other_run = graph.frontier();
    assert_eq!(run.ready(), [2, 4]);
    for index in [0, 1, 3, 5, usize::MAX] {
        assert_eq!(run.succeed(index), Err(NotReady { node: index }));
    }
    assert_eq!(run.ready(), [2, 4]);
    assert_eq!(run.succeed(2).unwrap(), [1, 3]);
    assert_eq!(run.ready(), [1, 3, 4]);
    assert!(run.succeed(3).unwrap().is_empty());
    assert_eq!(run.succeed(3), Err(NotReady { node: 3 }));
    assert_eq!(run.succeed(0), Err(NotReady { node: 0 }));
    assert_eq!(run.succeed(1).unwrap(), [0]);
    assert_eq!(run.ready(), [0, 4]);
    assert!(run.succeed(4).unwrap().is_empty());
    assert!(run.succeed(0).unwrap().is_empty());
    assert!(run.ready().is_empty());
    assert_eq!(other_run.ready(), [2, 4]);
}

#[test]
fn a_wide_barrier_waits_for_every_input() {
    let mut nodes: Vec<_> = (0..4096).map(|i| (i, vec![])).collect();
    nodes.push((4096, (0..4096).collect()));
    let graph = Graph::compile(&nodes).unwrap();
    let mut run = graph.frontier();
    for i in (1..4096).rev() {
        assert!(run.succeed(i).unwrap().is_empty());
    }
    assert_eq!(run.succeed(0).unwrap(), [4096]);
}

#[test]
fn an_empty_graph_is_complete() {
    let graph = Graph::compile::<u32>(&[]).unwrap();
    assert!(graph.frontier().ready().is_empty());
}

#[test]
fn all_four_node_graphs_agree_with_transitive_closure() {
    let mut accepted = 0;
    for mask in 0..4096 {
        let mut paths = [[false; 4]; 4];
        let mut bit = 0;
        let mut nodes = Vec::new();
        for (node, row) in paths.iter_mut().enumerate() {
            let mut parents = Vec::new();
            for (parent, edge) in row.iter_mut().enumerate() {
                if parent != node {
                    *edge = mask & (1 << bit) != 0;
                    if *edge {
                        parents.push(parent);
                    }
                    bit += 1;
                }
            }
            nodes.push((node, parents));
        }

        // Compute reachability independently. A cycle reaches its own start.
        for via in 0..4 {
            for from in 0..4 {
                for to in 0..4 {
                    paths[from][to] |= paths[from][via] && paths[via][to];
                }
            }
        }
        let result = Graph::compile(&nodes);
        if (0..4).any(|i| paths[i][i]) {
            assert_eq!(result.unwrap_err(), GraphError::Cycle, "{nodes:?}");
        } else {
            let graph = result.unwrap();
            let mut run = graph.frontier();
            let mut done = [false; 4];
            for _ in 0..4 {
                let expected: Vec<_> = nodes
                    .iter()
                    .filter(|(node, parents)| !done[*node] && parents.iter().all(|i| done[*i]))
                    .map(|(node, _)| *node)
                    .collect();
                assert_eq!(run.ready(), expected, "{nodes:?}");
                let node = expected[0];
                run.succeed(node).unwrap();
                done[node] = true;
            }
            assert!(run.ready().is_empty());
            accepted += 1;
        }
    }
    assert_eq!(accepted, 543);
}

#[test]
fn owned_frontier_survives_the_compiler_and_matches_borrowed_updates() {
    let dependencies = [
        ("lint", vec![]),
        ("tests", vec![]),
        ("report", vec!["tests", "lint"]),
    ];
    let graph = Graph::compile(&dependencies).unwrap();
    let mut borrowed = graph.frontier();
    let mut owned = Graph::compile(&dependencies).unwrap().into_frontier();
    for node in [2, 1, 1, 0, 2] {
        assert_eq!(owned.ready(), borrowed.ready());
        assert_eq!(owned.succeed(node), borrowed.succeed(node));
    }
    assert!(owned.ready().is_empty());
}
