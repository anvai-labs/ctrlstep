//! Optimized control for benchmarks/python/compare.py, never linked into the wheel.
use ctrlstep::Workflow;
use ctrlstep_graph::{Graph, Morsels, TryClaim};
use std::collections::{BTreeMap, VecDeque};
use std::hint::black_box;
use std::io::read_to_string;
use std::time::Instant;

fn traverse(nodes: &[(String, Vec<String>)]) -> usize {
    let mut frontier = Graph::compile(nodes).unwrap().into_frontier();
    let mut queue = VecDeque::from(frontier.ready());
    let mut digest = 0;
    while let Some(i) = queue.pop_front() {
        digest = 31 * digest % 1_000_003 + i + 1;
        queue.extend(frontier.succeed(i).unwrap());
    }
    digest
}

fn claims() -> usize {
    let work = Morsels::new(4097, 32, 1).unwrap();
    let mut digest = 0;
    loop {
        match work.try_claim() {
            TryClaim::Work(c) => {
                digest += c.range().start * 3 + c.range().end;
                c.finish().unwrap();
            }
            TryClaim::Drained => return digest,
            _ => panic!("single claimant stalled"),
        }
    }
}

fn local(spec: &str) -> usize {
    let w: Workflow = serde_json::from_str(spec).unwrap();
    let mut frontier = w.compile().unwrap().into_frontier();
    let mut queue = VecDeque::from(frontier.ready());
    let mut outputs = BTreeMap::new();
    while let Some(i) = queue.pop_front() {
        let task = &w.tasks[i];
        let value = 1 + task.needs.iter().map(|key| outputs[key]).sum::<usize>();
        outputs.insert(task.id.clone(), value);
        queue.extend(frontier.succeed(i).unwrap());
    }
    outputs.values().sum()
}

fn main() {
    let mut args = std::env::args().skip(1);
    let name = args.next().unwrap();
    let count: usize = args.next().unwrap().parse().unwrap();
    let spec = read_to_string(std::io::stdin()).unwrap();
    let workflow: Workflow = serde_json::from_str(&spec).unwrap();
    let nodes: Vec<_> = workflow
        .tasks
        .into_iter()
        .map(|t| (t.id, t.needs))
        .collect();
    let start = Instant::now();
    let mut total = 0;
    for _ in 0..count {
        total += black_box(match name.as_str() {
            "frontier" => traverse(black_box(&nodes)),
            "claims" => claims(),
            "local" => local(black_box(&spec)),
            _ => panic!("unknown workload"),
        });
    }
    println!("{} {total}", start.elapsed().as_nanos());
}
