//! Example trusted activity host. Set CTRLSTEP_ACTIVITY to receipt or lake-count.
use anyhow::{Context, ensure};
use ctrlstep::{Client, Lease, Outcome};
use serde_json::{Value, json};
use sqlx::{PgPool, postgres::PgPoolOptions};
use std::{env, time::Duration};

async fn count(pool: &PgPool, dataset: &str) -> anyhow::Result<Value> {
    let mut tx = pool.begin().await?;
    sqlx::query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        .execute(&mut *tx)
        .await?;
    // Pin the relation identity against DDL until the count and AM check finish.
    sqlx::query("LOCK TABLE ctrlstep_data.batch IN ACCESS SHARE MODE")
        .execute(&mut *tx)
        .await?;
    let managed:bool=sqlx::query_scalar("SELECT EXISTS(SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_am a
        ON a.oid=c.relam WHERE c.oid='ctrlstep_data.batch'::regclass AND a.amname='lakehouse' AND c.relkind='r')")
        .fetch_one(&mut *tx).await?;
    ensure!(
        managed,
        "registered source requires the lakehouse managed table access method"
    );
    let rows: i64 = sqlx::query_scalar("SELECT count(*) FROM ctrlstep_data.batch")
        .fetch_one(&mut *tx)
        .await?;
    tx.commit().await?;
    Ok(json!({"dataset":dataset,"rows":rows,"access_method":"lakehouse"}))
}

async fn execute(lease: &Lease, lake: Option<&(PgPool, String)>) -> anyhow::Result<Value> {
    match lake {
        Some((pool, dataset)) => count(pool, dataset).await,
        None => Ok(json!({"parents":lease.parents,"input":lease.input})),
    }
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let client = Client::new(
        &env::var("CTRLSTEP_URL")?,
        env::var("CTRLSTEP_WORKER_TOKEN")?,
    )?;
    let activity = env::var("CTRLSTEP_ACTIVITY").unwrap_or_else(|_| "receipt".into());
    let lake = match activity.as_str() {
        "lake-count" => Some((
            PgPoolOptions::new()
                .max_connections(2)
                .connect(&env::var("CTRLSTEP_LAKE_URL")?)
                .await?,
            env::var("CTRLSTEP_DATASET").context("set the enrolled dataset identifier")?,
        )),
        "receipt" => None,
        _ => anyhow::bail!("supported activities are receipt and lake-count"),
    };
    let once = env::args().skip(1).any(|a| a == "--once");
    loop {
        if let Some(lease) = client.claim(&activity).await? {
            let run = execute(&lease, lake.as_ref());
            tokio::pin!(run);
            let result = loop {
                tokio::select! {
                    result=&mut run=>break result,
                    _=tokio::time::sleep(Duration::from_millis(500))=>{client.renew(&lease.id).await?;}
                }
            };
            let outcome = match result {
                Ok(output) if output.to_string().len() <= 8192 => Outcome::Success { output },
                Ok(_) => Outcome::Failure {
                    error: "activity output exceeds 8192 bytes".into(),
                },
                Err(error) => {
                    eprintln!("activity failed: {error}");
                    Outcome::Failure {
                        error: "managed table read failed".into(),
                    }
                }
            };
            client.resolve(&lease.id.clone().resolve(outcome)).await?;
            if once {
                return Ok(());
            }
        } else {
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    }
}
