#![forbid(unsafe_code)]
#![deny(missing_docs)]
#![doc = include_str!("../README.md")]

use std::{borrow::Cow, collections::HashMap, fmt, hash::Hash};

mod morsels;
pub use morsels::{Cancelled, Claim, MorselError, Morsels, TryClaim};

/// A structural error. Positions are zero-based indices in the supplied input.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum GraphError {
    /// Two nodes share the same identifier.
    DuplicateNode {
        /// Index of the repeated node.
        node: usize,
    },
    /// One node lists the same prerequisite more than once.
    DuplicateDependency {
        /// Index of the dependent node.
        node: usize,
        /// Position of the repeated prerequisite in that node's list.
        dependency: usize,
    },
    /// A prerequisite does not have a node.
    MissingDependency {
        /// Index of the dependent node.
        node: usize,
        /// Position of the unknown prerequisite in that node's list.
        dependency: usize,
    },
    /// A node depends on itself directly or transitively.
    Cycle,
}

impl fmt::Display for GraphError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::DuplicateNode { node } => write!(f, "duplicate identifier at node {node}"),
            Self::DuplicateDependency { node, dependency } => {
                write!(
                    f,
                    "duplicate dependency at position {dependency} of node {node}"
                )
            }
            Self::MissingDependency { node, dependency } => {
                write!(
                    f,
                    "unknown dependency at position {dependency} of node {node}"
                )
            }
            Self::Cycle => f.write_str("dependency cycle"),
        }
    }
}

impl std::error::Error for GraphError {}

/// A completion referred to an unknown, blocked or already completed node.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct NotReady {
    /// The rejected node index.
    pub node: usize,
}

impl fmt::Display for NotReady {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "node {} is not ready", self.node)
    }
}

impl std::error::Error for NotReady {}

/// An immutable, validated dependency graph shared by independent runs.
#[derive(Debug)]
pub struct Graph {
    children: Vec<Vec<usize>>,
    degree: Vec<usize>,
}

impl Graph {
    /// Compile pairs of identifiers and their prerequisite identifiers.
    ///
    /// Input order defines the node indices used by every [`Frontier`].
    /// The graph stores only indices and counts, so the input can be dropped.
    /// An empty graph is valid. Expected time and space are linear in the
    /// number of nodes and dependencies for constant-cost identifier operations.
    ///
    /// # Errors
    ///
    /// Returns [`GraphError`] on duplicate identifiers, then on the first
    /// missing or repeated dependency in input order, then on a cycle.
    pub fn compile<N: Hash + Eq>(nodes: &[(N, Vec<N>)]) -> Result<Self, GraphError> {
        let mut ids = HashMap::with_capacity(nodes.len());
        for (node, (name, _)) in nodes.iter().enumerate() {
            if ids.insert(name, node).is_some() {
                return Err(GraphError::DuplicateNode { node });
            }
        }

        let mut children = vec![Vec::new(); nodes.len()];
        let mut degree = Vec::with_capacity(nodes.len());
        for (node, (_, parents)) in nodes.iter().enumerate() {
            for (dependency, name) in parents.iter().enumerate() {
                let &parent = ids
                    .get(name)
                    .ok_or(GraphError::MissingDependency { node, dependency })?;
                // Each node adds all its edges together in input order.
                if children[parent].last() == Some(&node) {
                    return Err(GraphError::DuplicateDependency { node, dependency });
                }
                children[parent].push(node);
            }
            degree.push(parents.len());
        }

        let graph = Self { children, degree };
        let mut run = graph.frontier();
        let mut ready = run.ready();
        let mut completed = 0;
        while let Some(node) = ready.pop() {
            run.complete_ready(node, &mut ready);
            completed += 1;
        }
        if completed != nodes.len() {
            return Err(GraphError::Cycle);
        }
        Ok(graph)
    }

    /// Start a fresh run with every node incomplete.
    pub fn frontier(&self) -> Frontier<'_> {
        Frontier {
            children: Cow::Borrowed(&self.children),
            remaining: self.degree.iter().copied().map(Some).collect(),
        }
    }

    /// Transfer the topology into an independent, owned run. This permits
    /// bindings and executors to retain it without borrowing a compiler.
    pub fn into_frontier(self) -> Frontier<'static> {
        Frontier {
            children: Cow::Owned(self.children),
            remaining: self.degree.into_iter().map(Some).collect(),
        }
    }
}

/// Per-run counts of unfinished prerequisites. Create with [`Graph::frontier`].
#[derive(Debug)]
pub struct Frontier<'a> {
    children: Cow<'a, [Vec<usize>]>,
    // None means completed. Some(0) means eligible for completion.
    remaining: Vec<Option<usize>>,
}

impl Frontier<'_> {
    /// Return all currently eligible, unfinished node indices in input order.
    ///
    /// This scans every node and does not reserve any of them. For incremental
    /// updates, start with this list and append the releases from [`Self::succeed`].
    pub fn ready(&self) -> Vec<usize> {
        self.remaining
            .iter()
            .enumerate()
            .filter_map(|(i, &count)| (count == Some(0)).then_some(i))
            .collect()
    }

    /// Mark a node complete and return only newly eligible indices in input order.
    ///
    /// This visits the node's direct dependents. Call only after accepting the
    /// result for this run. The caller owns attempt identity and retries.
    ///
    /// # Errors
    ///
    /// Returns [`NotReady`] without changing the run if the index is out of
    /// range, still has prerequisites or has already completed.
    pub fn succeed(&mut self, node: usize) -> Result<Vec<usize>, NotReady> {
        if self.remaining.get(node) != Some(&Some(0)) {
            return Err(NotReady { node });
        }
        let mut released = Vec::new();
        self.complete_ready(node, &mut released);
        Ok(released)
    }

    fn complete_ready(&mut self, node: usize, released: &mut Vec<usize>) {
        self.remaining[node] = None;
        for &child in &self.children[node] {
            // Each parent contributes one edge and can complete only once.
            let count = self.remaining[child]
                .as_mut()
                .expect("unfinished dependent");
            *count -= 1;
            if *count == 0 {
                released.push(child);
            }
        }
    }
}
