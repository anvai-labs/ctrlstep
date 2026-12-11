//! Concurrent one-step runs through the public API, including durable writes.
use anyhow::{Context, ensure};
use ctrlstep::{Client, Outcome, Workflow};
use serde_json::json;
use std::{
    env,
    time::{Duration, Instant},
};
use tokio::task::JoinSet;
use uuid::Uuid;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let n: usize = env::args().nth(1).unwrap_or_else(|| "200".into()).parse()?;
    let concurrency: usize = env::args().nth(2).unwrap_or_else(|| "8".into()).parse()?;
    ensure!(
        n > 0 && (1..=256).contains(&concurrency),
        "supply positive runs, concurrency 1..256"
    );
    let url = env::var("CTRLSTEP_URL")?;
    let admin = Client::new(&url, env::var("CTRLSTEP_OPERATOR_TOKEN")?)?;
    let worker = Client::new(&url, env::var("CTRLSTEP_WORKER_TOKEN")?)?;
    let batch = Uuid::new_v4().simple().to_string();
    let activity = format!("bench-{batch}");
    let start = Instant::now();
    let mut jobs = JoinSet::new();
    for lane in 0..concurrency.min(n) {
        let (admin, worker, activity, batch) = (
            admin.clone(),
            worker.clone(),
            activity.clone(),
            batch.clone(),
        );
        jobs.spawn(async move {
            let mut submitted = Vec::new();
            for i in (lane..n).step_by(concurrency) {
                let g: Workflow = serde_json::from_value(
                    json!({"key":format!("{batch}-{i}"),"name":"bench","version":"v1",
                    "tasks":[{"id":"a","activity":activity}]}),
                )?;
                let sent = Instant::now();
                let id = admin.submit(&g).await?;
                let lease = loop {
                    if let Some(l) = worker.claim(&activity).await? {
                        break l;
                    }
                    tokio::time::sleep(Duration::from_millis(1)).await;
                };
                let completed_run = lease.id.run_id;
                worker
                    .resolve(&lease.id.resolve(Outcome::Success { output: json!(1) }))
                    .await?;
                submitted.push((id, sent, completed_run, Instant::now()));
            }
            anyhow::Ok(submitted)
        });
    }
    let mut ids = vec![];
    while let Some(completed) = jobs.join_next().await {
        ids.extend(completed??);
    }
    let elapsed = start.elapsed();
    let finishes: std::collections::HashMap<_, _> =
        ids.iter().map(|(_, _, id, end)| (*id, *end)).collect();
    let mut latency_ms = Vec::with_capacity(n);
    for (id, sent, _, _) in &ids {
        let end = finishes.get(id).context("missing completion")?;
        latency_ms.push(end.duration_since(*sent).as_secs_f64() * 1000.0);
        ensure!(
            admin
                .run(*id)
                .await?
                .get("state")
                .context("missing state")?
                == "succeeded",
            "unfinished run"
        );
    }
    latency_ms.sort_by(f64::total_cmp);
    let percentile = |p: usize| latency_ms[(p * n).div_ceil(100) - 1];
    println!(
        "{}",
        json!({"runs":n,"steps":n,"concurrency":concurrency,"elapsed_ms":elapsed.as_millis(),
        "p50_ms":percentile(50),"p95_ms":percentile(95),"p99_ms":percentile(99),
        "durable_steps_per_second":n as f64/elapsed.as_secs_f64()})
    );
    Ok(())
}
