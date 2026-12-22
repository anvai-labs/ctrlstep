use ctrlstep::Workflow;
use serde_json::{Value, json};

fn graph(tasks: Value) -> Workflow {
    serde_json::from_value(json!({"key":"batch-1","name":"import","version":"v1","tasks":tasks}))
        .unwrap()
}

#[test]
fn accepts_a_join_declared_before_its_parents() {
    assert!(
        graph(json!([{"id":"join","activity":"save","needs":["a","b"]},
        {"id":"a","activity":"check"},{"id":"b","activity":"check"}]))
        .validate()
        .is_ok()
    );
}

#[test]
fn rejects_invalid_graphs_before_any_write() {
    for tasks in [
        json!([]),
        json!([{"id":"a","activity":"x","needs":["b"]}]),
        json!([{"id":"a","activity":"x","needs":["b"]},{"id":"b","activity":"x","needs":["a"]}]),
        json!([{"id":"a","activity":"x"},{"id":"a","activity":"z"}]),
        json!([{"id":"a","activity":"x"},{"id":"b","activity":"x","needs":["a","a"]}]),
        json!([{"id":"a","activity":"x","max_attempts":0}]),
        json!([{"id":"a","activity":"x","max_attempts":9}]),
        json!([{"id":"bad/id","activity":"x"}]),
    ] {
        assert!(graph(tasks.clone()).validate().is_err(), "{tasks}");
    }
}

#[test]
fn workflow_validation_preserves_error_messages_and_precedence() {
    let policy = "invalid task or retry policy";
    let dependency = "duplicate or missing dependency";
    for (tasks, error) in [
        (
            json!([{"id":"a","activity":"x","needs":["a"]}]),
            "dependency cycle",
        ),
        (
            json!([{"id":"a","activity":"x","needs":["missing"]}]),
            dependency,
        ),
        (
            json!([{"id":"a","activity":"x","needs":["a","a"]}]),
            dependency,
        ),
        (
            json!([{"id":"a","activity":""},{"id":"a","activity":"x"}]),
            "duplicate task ID",
        ),
        (
            json!([{"id":"a","activity":"","needs":["missing"]}]),
            policy,
        ),
        (
            json!([{"id":"a","activity":"x","needs":["missing"]},{"id":"b","activity":""}]),
            dependency,
        ),
        (
            json!([{"id":"a","activity":"x","needs":["a"]},{"id":"b","activity":""}]),
            policy,
        ),
    ] {
        assert_eq!(graph(tasks).validate(), Err(error));
    }
}

#[test]
fn workflow_task_limit_is_separate_from_graph_validation() {
    let nodes: Vec<(usize, Vec<usize>)> = (0usize..65)
        .map(|i| (i, i.checked_sub(1).into_iter().collect()))
        .collect();
    assert!(ctrlstep_graph::Graph::compile(&nodes).is_ok());
    let tasks: Vec<_> = nodes
        .iter()
        .map(|(id, parents)| {
            let needs: Vec<_> = parents.iter().map(usize::to_string).collect();
            json!({"id": id.to_string(), "activity": "x", "needs": needs})
        })
        .collect();
    assert!(graph(json!(&tasks[..64])).validate().is_ok());
    assert_eq!(
        graph(json!(tasks)).validate(),
        Err("invalid task count or initial delay")
    );
}

#[test]
fn validated_workflow_can_drive_an_embedded_run() {
    let join = graph(
        json!([{"id":"write","activity":"save","needs":["validate"]},
                           {"id":"validate","activity":"lint"}]),
    );
    let mut run = join.compile().unwrap().into_frontier();
    assert_eq!(run.ready(), [1]);
    assert_eq!(run.succeed(1).unwrap(), [0]);
    assert_eq!(
        graph(json!([])).compile().unwrap_err(),
        "invalid task count or initial delay"
    );
}
