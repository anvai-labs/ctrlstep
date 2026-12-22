use axum::{
    Json,
    http::StatusCode,
    response::{IntoResponse, Response},
};
use ctrlstep::{LeaseId, Outcome, Resolution, Workflow};
use serde_json::{Value, json};
use sqlx::{PgPool, Postgres, Row, Transaction};
use uuid::Uuid;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("{0}")]
    Invalid(&'static str),
    #[error("{0}")]
    Conflict(&'static str),
    #[error("run not found")]
    Missing,
    #[error(transparent)]
    Db(#[from] sqlx::Error),
}
impl IntoResponse for Error {
    fn into_response(self) -> Response {
        let (status, msg) = match self {
            Self::Invalid(msg) => (StatusCode::BAD_REQUEST, msg),
            Self::Conflict(msg) => (StatusCode::CONFLICT, msg),
            Self::Missing => (StatusCode::NOT_FOUND, "run not found"),
            Self::Db(e) => {
                eprintln!("database error: {e}");
                (StatusCode::SERVICE_UNAVAILABLE, "database unavailable")
            }
        };
        (status, Json(json!({"error":msg}))).into_response()
    }
}
type Tx<'a> = Transaction<'a, Postgres>;
type Result<T> = std::result::Result<T, Error>;

#[derive(Clone)]
pub struct Store {
    pub db: PgPool,
    pub lease_seconds: i32,
}

async fn event(
    tx: &mut Tx<'_>,
    run: Uuid,
    task: Option<&str>,
    kind: &str,
    detail: Option<&str>,
) -> Result<()> {
    sqlx::query("INSERT INTO cs_events(run_id,task,kind,detail) VALUES($1,$2,$3,$4)")
        .bind(run)
        .bind(task)
        .bind(kind)
        .bind(detail)
        .execute(&mut **tx)
        .await?;
    Ok(())
}

async fn lock(tx: &mut Tx<'_>, run: Uuid) -> Result<String> {
    sqlx::query_scalar("SELECT state FROM cs_runs WHERE id=$1 FOR UPDATE")
        .bind(run)
        .fetch_optional(&mut **tx)
        .await?
        .ok_or(Error::Missing)
}

async fn finish(tx: &mut Tx<'_>, run: Uuid, state: &str) -> Result<()> {
    sqlx::query(
        "UPDATE cs_tasks SET state='cancelled',token=NULL,deadline=NULL
                 WHERE run_id=$1 AND state IN ('ready','blocked','leased')",
    )
    .bind(run)
    .execute(&mut **tx)
    .await?;
    sqlx::query("UPDATE cs_runs SET state=$2 WHERE id=$1")
        .bind(run)
        .bind(state)
        .execute(&mut **tx)
        .await?;
    event(tx, run, None, &format!("run_{state}"), None).await
}

async fn failed_attempt(
    tx: &mut Tx<'_>,
    run: Uuid,
    task: &str,
    kind: &str,
    reason: &str,
) -> Result<()> {
    let exhausted: bool = sqlx::query_scalar(
        "UPDATE cs_tasks SET token=NULL,deadline=NULL,
        state=CASE WHEN attempt>=max_attempts THEN 'failed' ELSE 'ready' END,
        available_at=clock_timestamp()+retry_seconds * interval '1 second'
        WHERE run_id=$1 AND id=$2 RETURNING state='failed'",
    )
    .bind(run)
    .bind(task)
    .fetch_one(&mut **tx)
    .await?;
    event(tx, run, Some(task), kind, Some(reason)).await?;
    if exhausted {
        finish(tx, run, "failed").await?;
    }
    Ok(())
}

impl Store {
    pub async fn schema(&self) -> Result<()> {
        let mut tx = self.db.begin().await?;
        sqlx::query("SELECT pg_advisory_xact_lock(1085216697)")
            .execute(&mut *tx)
            .await?;
        sqlx::raw_sql(include_str!("schema.sql"))
            .execute(&mut *tx)
            .await?;
        tx.commit().await?;
        Ok(())
    }

    pub async fn submit(&self, w: Workflow) -> Result<Uuid> {
        w.validate().map_err(Error::Invalid)?;
        let mut tx = self.db.begin().await?;
        let id = enqueue(&mut tx, &w).await?;
        tx.commit().await?;
        Ok(id)
    }
    pub async fn runs(&self) -> Result<Value> {
        let rows:Vec<Value>=sqlx::query_scalar("SELECT jsonb_build_object('id',id,'key',request_key,
            'state',state,'created_at',created_at) FROM cs_runs ORDER BY created_at DESC,id LIMIT 50")
            .fetch_all(&self.db).await?;
        Ok(json!({"runs":rows}))
    }
    pub async fn usage(&self) -> Result<Value> {
        Ok(sqlx::query_scalar("SELECT jsonb_build_object('runs',(SELECT count(*) FROM cs_runs),
            'attempts',coalesce(sum(attempt),0),'successful_tasks',count(*) FILTER(WHERE state='succeeded')) FROM cs_tasks")
            .fetch_one(&self.db).await?)
    }
    pub async fn detail(&self, id: Uuid) -> Result<Value> {
        sqlx::query_scalar("SELECT jsonb_build_object('id',r.id,'state',r.state,'created_at',r.created_at,
            'request',r.definition,'tasks',(SELECT jsonb_agg(jsonb_build_object('id',id,'state',state,
            'attempt',attempt,'output',output,'available_at',available_at,'deadline',deadline) ORDER BY id)
            FROM cs_tasks WHERE run_id=r.id),'events',(SELECT jsonb_agg(to_jsonb(e)-'run_id' ORDER BY seq)
            FROM cs_events e WHERE run_id=r.id)) FROM cs_runs r WHERE r.id=$1").bind(id)
            .fetch_optional(&self.db).await?.ok_or(Error::Missing)
    }
    pub async fn cancel(&self, id: Uuid) -> Result<()> {
        let mut tx = self.db.begin().await?;
        match lock(&mut tx, id).await?.as_str() {
            "running" => finish(&mut tx, id, "cancelled").await?,
            "cancelled" => (),
            _ => return Err(Error::Conflict("run already terminal")),
        }
        tx.commit().await?;
        Ok(())
    }
    pub async fn claim(&self, activity: &str) -> Result<Option<Value>> {
        if !ctrlstep::identifier(activity) {
            return Err(Error::Invalid("invalid activity"));
        }
        let mut tx = self.db.begin().await?;
        let candidate:Option<Uuid>=sqlx::query_scalar("SELECT r.id FROM cs_tasks t JOIN cs_runs r ON r.id=t.run_id
            WHERE t.activity=$1 AND t.state='ready' AND r.state='running' AND t.available_at<=statement_timestamp()
            ORDER BY t.available_at,r.id,t.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED")
            .bind(activity).fetch_optional(&mut *tx).await?;
        let Some(run) = candidate else {
            tx.commit().await?;
            return Ok(None);
        };
        let lease=sqlx::query_scalar("WITH leased AS (
            UPDATE cs_tasks SET state='leased',token=$3,attempt=attempt+1,
            deadline=clock_timestamp()+$4::int*interval '1 second' WHERE run_id=$1 AND id=(
                SELECT id FROM cs_tasks WHERE run_id=$1 AND activity=$2 AND state='ready'
                AND available_at<=statement_timestamp() ORDER BY available_at,id LIMIT 1)
            RETURNING *) SELECT jsonb_build_object('run_id',$1::uuid,'task',l.id,'token',l.token,
            'attempt',l.attempt,'input',r.definition->'input','parents',coalesce((SELECT jsonb_object_agg(p.id,p.output)
            FROM cs_tasks p WHERE p.run_id=$1 AND p.id=ANY(l.needs)),'{}'::jsonb))
            FROM leased l JOIN cs_runs r ON l.run_id=r.id").bind(run).bind(activity)
            .bind(Uuid::new_v4()).bind(self.lease_seconds).fetch_optional(&mut *tx).await?;
        if let Some(v) = &lease {
            let v: &Value = v;
            event(&mut tx, run, v["task"].as_str(), "task_claimed", None).await?;
        }
        tx.commit().await?;
        Ok(lease)
    }
    pub async fn renew(&self, id: LeaseId) -> Result<()> {
        let mut tx = self.db.begin().await?;
        lock(&mut tx, id.run_id).await?;
        let n=sqlx::query("UPDATE cs_tasks SET deadline=clock_timestamp()+$4::int*interval '1 second'
            WHERE run_id=$1 AND id=$2 AND state='leased' AND token=$3 AND deadline>clock_timestamp()")
            .bind(id.run_id).bind(id.task).bind(id.token).bind(self.lease_seconds).execute(&mut *tx).await?.rows_affected();
        if n == 0 {
            return Err(Error::Conflict("lease no longer current"));
        }
        tx.commit().await?;
        Ok(())
    }
    pub async fn resolve(&self, r: Resolution) -> Result<()> {
        let mut tx = self.db.begin().await?;
        let id = r.run_id;
        lock(&mut tx, id).await?;
        let current: bool = sqlx::query_scalar(
            "SELECT EXISTS(SELECT FROM cs_tasks WHERE run_id=$1 AND id=$2
            AND token=$3 AND state='leased' AND deadline>clock_timestamp())",
        )
        .bind(id)
        .bind(&r.task)
        .bind(r.token)
        .fetch_one(&mut *tx)
        .await?;
        if !current {
            return Err(Error::Conflict("lease no longer current"));
        }
        match r.outcome {
            Outcome::Failure { error } => {
                if error.len() > 2048 {
                    return Err(Error::Invalid("error exceeds 2048 bytes"));
                }
                failed_attempt(&mut tx, id, &r.task, "task_failed", &error).await?;
            }
            Outcome::Success { output } => {
                ctrlstep::validate_payload(&output).map_err(Error::Invalid)?;
                if output.to_string().len() > 8192 {
                    return Err(Error::Invalid("output exceeds 8192 bytes"));
                }
                sqlx::query("UPDATE cs_tasks SET state='succeeded',output=$3,token=NULL,deadline=NULL WHERE run_id=$1 AND id=$2")
                    .bind(id).bind(&r.task).bind(output).execute(&mut *tx).await?;
                event(&mut tx, id, Some(&r.task), "task_succeeded", None).await?;
                sqlx::query("UPDATE cs_tasks c SET state='ready',available_at=clock_timestamp() WHERE c.run_id=$1
                    AND c.state='blocked' AND $2=ANY(c.needs) AND NOT EXISTS(SELECT FROM cs_tasks p
                    WHERE p.run_id=c.run_id AND p.id=ANY(c.needs) AND p.state<>'succeeded')")
                    .bind(id).bind(&r.task).execute(&mut *tx).await?;
                let done:bool=sqlx::query_scalar("SELECT NOT EXISTS(SELECT FROM cs_tasks WHERE run_id=$1 AND state<>'succeeded')")
                    .bind(id).fetch_one(&mut *tx).await?;
                if done {
                    finish(&mut tx, id, "succeeded").await?;
                }
            }
        }
        tx.commit().await?;
        Ok(())
    }
    pub async fn expire_one(&self) -> Result<bool> {
        let mut tx = self.db.begin().await?;
        let row = sqlx::query(
            "SELECT r.id,t.id AS task FROM cs_tasks t JOIN cs_runs r ON r.id=t.run_id
            WHERE r.state='running' AND t.state='leased' AND t.deadline<=statement_timestamp()
            ORDER BY t.deadline LIMIT 1 FOR UPDATE OF r SKIP LOCKED",
        )
        .fetch_optional(&mut *tx)
        .await?;
        if let Some(row) = row {
            let run: Uuid = row.get("id");
            let task: String = row.get("task");
            let expired: bool = sqlx::query_scalar(
                "SELECT state='leased' AND deadline<=clock_timestamp()
                FROM cs_tasks WHERE run_id=$1 AND id=$2",
            )
            .bind(run)
            .bind(&task)
            .fetch_one(&mut *tx)
            .await?;
            if expired {
                failed_attempt(
                    &mut tx,
                    run,
                    &task,
                    "lease_expired",
                    "lease deadline exceeded",
                )
                .await?;
            }
            tx.commit().await?;
            return Ok(true);
        }
        tx.commit().await?;
        Ok(false)
    }
}

#[path = "schedule.rs"]
mod schedule;

async fn enqueue(tx: &mut Tx<'_>, w: &Workflow) -> Result<Uuid> {
    let definition = json!(&w);
    let id = Uuid::now_v7();
    let inserted = sqlx::query(
        "INSERT INTO cs_runs(id,request_key,definition) VALUES($1,$2,$3)
              ON CONFLICT(request_key) DO NOTHING",
    )
    .bind(id)
    .bind(&w.key)
    .bind(&definition)
    .execute(&mut **tx)
    .await?
    .rows_affected();
    if inserted == 0 {
        let row = sqlx::query("SELECT id,definition=$2 AS same FROM cs_runs WHERE request_key=$1")
            .bind(&w.key)
            .bind(&definition)
            .fetch_one(&mut **tx)
            .await?;
        if !row.get::<bool, _>("same") {
            return Err(Error::Conflict("idempotency key already used"));
        }

        return Ok(row.get("id"));
    }
    sqlx::query("INSERT INTO cs_tasks(run_id,id,activity,needs,state,max_attempts,retry_seconds,available_at)
            SELECT $1,t.id,t.activity,t.needs,CASE WHEN cardinality(t.needs)=0 THEN 'ready' ELSE 'blocked' END,
            t.max_attempts,t.retry_seconds,statement_timestamp()+$3::int * interval '1 second'
            FROM jsonb_to_recordset($2) AS t(id text,activity text,needs text[],max_attempts int,retry_seconds int)")
            .bind(id).bind(&definition["tasks"]).bind(w.delay_seconds).execute(&mut **tx).await?;
    event(tx, id, None, "run_submitted", None).await?;

    Ok(id)
}
