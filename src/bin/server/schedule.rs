use super::{Error, Result, Store, enqueue};
use ctrlstep::{Schedule, Workflow};
use serde_json::{Value, json};
use sqlx::Row;
use uuid::Uuid;

impl Store {
    pub async fn register(&self, spec: Schedule) -> Result<Uuid> {
        spec.workflow.validate().map_err(Error::Invalid)?;
        if !(1..=2_592_000).contains(&spec.every_seconds) {
            return Err(Error::Invalid("interval must be 1–2592000 seconds"));
        }
        let id = Uuid::new_v4();
        let graph = json!(&spec.workflow);
        let mut tx = self.db.begin().await?;
        let inserted=sqlx::query("INSERT INTO cs_schedules(id,schedule_key,workflow,every_seconds,next_due)
            VALUES($1,$2,$3,$4,clock_timestamp()+$4::int*interval '1 second') ON CONFLICT(schedule_key) DO NOTHING")
            .bind(id).bind(&spec.workflow.key).bind(&graph).bind(spec.every_seconds).execute(&mut *tx).await?;
        let result = if inserted.rows_affected() == 0 {
            sqlx::query_scalar("SELECT id FROM cs_schedules WHERE schedule_key=$1 AND workflow=$2 AND every_seconds=$3")
                .bind(spec.workflow.key).bind(graph).bind(spec.every_seconds).fetch_optional(&mut *tx).await?
                .ok_or(Error::Conflict("schedule key already used"))?
        } else {
            id
        };
        tx.commit().await?;
        Ok(result)
    }

    pub async fn schedules(&self) -> Result<Value> {
        let schedules:Vec<Value>=sqlx::query_scalar("SELECT to_jsonb(s) FROM
            (SELECT id,schedule_key,every_seconds,next_due,paused FROM cs_schedules ORDER BY created_at DESC,id LIMIT 50) s")
            .fetch_all(&self.db).await?;
        Ok(json!({"schedules":schedules}))
    }

    pub async fn set_paused(&self, id: Uuid, paused: bool) -> Result<()> {
        let changed=sqlx::query("UPDATE cs_schedules SET next_due=CASE WHEN paused AND NOT $2
            THEN clock_timestamp()+every_seconds*interval '1 second' ELSE next_due END, paused=$2 WHERE id=$1")
            .bind(id).bind(paused).execute(&self.db).await?;
        if changed.rows_affected() == 0 {
            return Err(Error::Missing);
        }
        Ok(())
    }

    pub async fn tick(&self) -> Result<bool> {
        let mut tx = self.db.begin().await?;
        let due=sqlx::query("WITH picked AS (
            SELECT id,next_due+floor(extract(epoch FROM (statement_timestamp()-next_due))/every_seconds)::bigint
                *every_seconds*interval '1 second' AS slot
            FROM cs_schedules WHERE NOT paused AND next_due<=statement_timestamp()
            ORDER BY next_due,id LIMIT 1 FOR UPDATE SKIP LOCKED)
            UPDATE cs_schedules s SET next_due=p.slot+s.every_seconds*interval '1 second'
            FROM picked p WHERE s.id=p.id
            RETURNING s.id,s.workflow,floor(extract(epoch FROM p.slot)*1000)::bigint AS slot")
            .fetch_optional(&mut *tx).await?;
        let Some(row) = due else {
            tx.commit().await?;
            return Ok(false);
        };
        let id: Uuid = row.get("id");
        let slot: i64 = row.get("slot");
        let mut workflow = row.try_get::<sqlx::types::Json<Workflow>, _>("workflow")?.0;
        workflow.key = format!("cs-slot-{id}-{slot}");
        enqueue(&mut tx, &workflow).await?;
        tx.commit().await?;
        Ok(true)
    }
}
