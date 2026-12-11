//! CtrlStep's v1 wire types and pooled HTTP client.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, HashSet};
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

impl Workflow {
    pub fn validate(&self) -> Result<(), &'static str> {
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
        let ids: HashSet<_> = self.tasks.iter().map(|t| &t.id).collect();
        if ids.len() != self.tasks.len() {
            return Err("duplicate task ID");
        }
        for task in &self.tasks {
            if !identifier(&task.id)
                || !identifier(&task.activity)
                || !(1..=8).contains(&task.max_attempts)
                || !(0..=86400).contains(&task.retry_seconds)
            {
                return Err("invalid task or retry policy");
            }
            let parents: HashSet<_> = task.needs.iter().collect();
            if parents.len() != task.needs.len() || !parents.is_subset(&ids) {
                return Err("duplicate or missing dependency");
            }
        }
        let mut resolved = HashSet::new();
        while resolved.len() < ids.len() {
            let before = resolved.len();
            for task in &self.tasks {
                if task.needs.iter().all(|p| resolved.contains(p)) {
                    resolved.insert(&task.id);
                }
            }
            if before == resolved.len() {
                return Err("dependency cycle");
            }
        }
        Ok(())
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
