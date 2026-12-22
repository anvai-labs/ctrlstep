//! CtrlStep's v1 wire types and pooled HTTP client.
use ctrlstep_graph::{Graph, GraphError};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use uuid::Uuid;

pub mod client;
pub use client::Client;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Workflow {
    pub key: String,
    pub name: String,
    pub version: String,
    pub tasks: Vec<Task>,
    #[serde(default)]
    pub input: Value,
    #[serde(default)]
    pub delay_seconds: i32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Task {
    pub id: String,
    pub activity: String,
    #[serde(default)]
    pub needs: Vec<String>,
    #[serde(default = "default_attempts")]
    pub max_attempts: i32,
    #[serde(default)]
    pub retry_seconds: i32,
}

fn default_attempts() -> i32 {
    3
}

pub fn identifier(s: &str) -> bool {
    (1..=128).contains(&s.len())
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"-_".contains(&c))
}

/// Enforce the same numeric domain before persisting inputs and outputs.
/// JSONB may expand the shortest decimal spelling of a large integral float
/// into a different integer. Keep exact integer tokens on the integer path.
pub fn validate_payload(value: &Value) -> Result<(), &'static str> {
    match value {
        Value::Number(n) if n.is_f64() => {
            if n.as_f64().is_some_and(|x| x.abs() >= (1_u64 << 53) as f64) {
                return Err("float magnitude must be below 2^53, use a JSON integer or string");
            }
        }
        Value::Array(a) => a.iter().try_for_each(validate_payload)?,
        Value::Object(o) => o.values().try_for_each(validate_payload)?,
        _ => {}
    }
    Ok(())
}

impl Workflow {
    pub fn validate(&self) -> Result<(), &'static str> {
        self.compile().map(drop)
    }

    /// Apply the same v1 checks as submission and retain the validated topology.
    /// The caller owns dispatch, result acceptance and retry policy.
    pub fn compile(&self) -> Result<Graph, &'static str> {
        if self.key.starts_with("cs-slot-") {
            return Err("reserved workflow key prefix");
        }
        if ![&self.name, &self.version, &self.key]
            .into_iter()
            .all(|v| identifier(v))
        {
            return Err("invalid workflow key, name or version");
        }
        if !(1..=64).contains(&self.tasks.len()) || !(0..=2_592_000).contains(&self.delay_seconds) {
            return Err("invalid task count or initial delay");
        }
        let nodes: Vec<_> = self
            .tasks
            .iter()
            .map(|task| (&task.id, task.needs.iter().collect()))
            .collect();
        // Preserve v1 error precedence. Check duplicate IDs first, then each
        // task's policy before its dependencies, and finally cycles.
        let (policy_count, result) = match Graph::compile(&nodes) {
            Err(GraphError::DuplicateNode { .. }) => return Err("duplicate task ID"),
            Err(
                GraphError::DuplicateDependency { node, .. }
                | GraphError::MissingDependency { node, .. },
            ) => (node + 1, Err("duplicate or missing dependency")),
            Err(GraphError::Cycle) => (self.tasks.len(), Err("dependency cycle")),
            Ok(graph) => (self.tasks.len(), Ok(graph)),
        };
        for task in &self.tasks[..policy_count] {
            if !identifier(&task.id)
                || !identifier(&task.activity)
                || !(1..=8).contains(&task.max_attempts)
                || !(0..=86400).contains(&task.retry_seconds)
            {
                return Err("invalid task or retry policy");
            }
        }
        let graph = result?;
        validate_payload(&self.input)?;
        Ok(graph)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LeaseId {
    pub run_id: Uuid,
    pub task: String,
    pub token: Uuid,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Lease {
    #[serde(flatten)]
    pub id: LeaseId,
    pub attempt: i32,
    pub input: Value,
    pub parents: BTreeMap<String, Value>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "snake_case", deny_unknown_fields)]
pub enum Outcome {
    Success { output: Value },
    Failure { error: String },
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Resolution {
    pub run_id: Uuid,
    pub task: String,
    pub token: Uuid,
    pub outcome: Outcome,
}

impl LeaseId {
    pub fn resolve(self, outcome: Outcome) -> Resolution {
        Resolution {
            run_id: self.run_id,
            task: self.task,
            token: self.token,
            outcome,
        }
    }
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Schedule {
    pub workflow: Workflow,
    pub every_seconds: i32,
}
