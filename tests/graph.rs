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
