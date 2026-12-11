#[path = "server/store.rs"]
mod store;
use anyhow::{Context, ensure};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Path, Request, State},
    http::StatusCode,
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{get, post},
};
use ctrlstep::{LeaseId, Resolution, Workflow};
use serde::Deserialize;
use serde_json::{Value, json};
use sqlx::postgres::PgPoolOptions;
use std::{env, sync::Arc, time::Duration};
use store::{Error, Store};
use uuid::Uuid;
type Reply = Result<Json<Value>, Error>;

async fn authorize(State(expected): State<Arc<str>>, req: Request, next: Next) -> Response {
    if req
        .headers()
        .get("authorization")
        .and_then(|x| x.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
        != Some(&expected)
    {
        return (
            StatusCode::UNAUTHORIZED,
            Json(json!({"error":"invalid service credential"})),
        )
            .into_response();
    }
    next.run(req).await
}
async fn submit(State(s): State<Store>, Json(w): Json<Workflow>) -> Reply {
    Ok(Json(json!({"id":s.submit(w).await?})))
}
async fn runs(State(s): State<Store>) -> Reply {
    Ok(Json(s.runs().await?))
}
async fn run(State(s): State<Store>, Path(id): Path<Uuid>) -> Reply {
    Ok(Json(s.detail(id).await?))
}
async fn cancel(State(s): State<Store>, Path(id): Path<Uuid>) -> Reply {
    s.cancel(id).await?;
    Ok(Json(json!({"state":"cancelled"})))
}
async fn usage(State(s): State<Store>) -> Reply {
    Ok(Json(s.usage().await?))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Claim {
    activity: String,
}
async fn claim(State(s): State<Store>, Json(q): Json<Claim>) -> Reply {
    Ok(Json(json!(s.claim(&q.activity).await?)))
}
async fn renew(State(s): State<Store>, Json(id): Json<LeaseId>) -> Reply {
    s.renew(id).await?;
    Ok(Json(json!({})))
}
async fn resolve(State(s): State<Store>, Json(r): Json<Resolution>) -> Reply {
    s.resolve(r).await?;
    Ok(Json(json!({})))
}
async fn health(State(s): State<Store>) -> Reply {
    sqlx::query("SELECT 1").execute(&s.db).await?;
    Ok(Json(json!({"status":"ok"})))
}

async fn register(State(s): State<Store>, Json(spec): Json<ctrlstep::Schedule>) -> Reply {
    Ok(Json(json!({"id":s.register(spec).await?})))
}
async fn schedules(State(s): State<Store>) -> Reply {
    Ok(Json(s.schedules().await?))
}
async fn pause(State(s): State<Store>, Path(id): Path<Uuid>) -> Reply {
    s.set_paused(id, true).await?;
    Ok(Json(json!({"paused":true})))
}
async fn resume(State(s): State<Store>, Path(id): Path<Uuid>) -> Reply {
    s.set_paused(id, false).await?;
    Ok(Json(json!({"paused":false})))
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let op = env::var("CTRLSTEP_OPERATOR_TOKEN").context("set CTRLSTEP_OPERATOR_TOKEN")?;
    let wk = env::var("CTRLSTEP_WORKER_TOKEN").context("set CTRLSTEP_WORKER_TOKEN")?;
    ensure!(
        op != wk
            && [&op, &wk]
                .iter()
                .all(|s| s.len() >= 16 && s.bytes().all(|b| b.is_ascii_graphic())),
        "use distinct printable service credentials of at least 16 bytes"
    );
    let lease_seconds = env::var("CTRLSTEP_LEASE_SECONDS")
        .unwrap_or_else(|_| "30".into())
        .parse()?;
    ensure!(
        (1..=3600).contains(&lease_seconds),
        "lease duration must be 1–3600 seconds"
    );
    let s = Store {
        db: PgPoolOptions::new()
            .max_connections(16)
            .acquire_timeout(Duration::from_secs(5))
            .connect(&env::var("DATABASE_URL")?)
            .await?,
        lease_seconds,
    };
    s.schema().await?;
    let reaper = s.clone();
    tokio::spawn(async move {
        loop {
            for _ in 0..64 {
                match reaper.expire_one().await {
                    Ok(true) => (),
                    Ok(false) => break,
                    Err(e) => {
                        eprintln!("lease recovery: {e}");
                        break;
                    }
                }
            }
            for _ in 0..64 {
                match reaper.tick().await {
                    Ok(true) => (),
                    Ok(false) => break,
                    Err(e) => {
                        eprintln!("schedule tick: {e}");
                        break;
                    }
                }
            }
            tokio::time::sleep(Duration::from_millis(150)).await;
        }
    });
    let admin = Router::new()
        .route("/v1/schedules", get(schedules).post(register))
        .route("/v1/schedules/{id}/pause", post(pause))
        .route("/v1/schedules/{id}/resume", post(resume))
        .route("/v1/runs", get(runs).post(submit))
        .route("/v1/runs/{id}", get(run))
        .route("/v1/runs/{id}/cancel", post(cancel))
        .route("/v1/usage", get(usage))
        .route_layer(middleware::from_fn_with_state(
            Arc::<str>::from(op),
            authorize,
        ));
    let workers = Router::new()
        .route("/v1/claim", post(claim))
        .route("/v1/renew", post(renew))
        .route("/v1/resolve", post(resolve))
        .route_layer(middleware::from_fn_with_state(
            Arc::<str>::from(wk),
            authorize,
        ));
    let ui = Router::new()
        .route(
            "/ui",
            get(async || axum::response::Html(include_str!("../../ui/index.html"))),
        )
        .route(
            "/ui/graph.js",
            get(async || {
                (
                    [("Content-Type", "text/javascript")],
                    include_str!("../../ui/graph.js"),
                )
            }),
        )
        .route(
            "/ui/inspector.js",
            get(async || {
                (
                    [("Content-Type", "text/javascript")],
                    include_str!("../../ui/inspector.js"),
                )
            }),
        )
        .route(
            "/ui/inspector.css",
            get(async || {
                (
                    [("Content-Type", "text/css")],
                    include_str!("../../ui/inspector.css"),
                )
            }),
        );
    let app = admin
        .merge(ui)
        .merge(workers)
        .route("/healthz", get(health))
        .layer(DefaultBodyLimit::max(65536))
        .with_state(s);
    let listener = tokio::net::TcpListener::bind(
        env::var("CTRLSTEP_LISTEN").unwrap_or_else(|_| "127.0.0.1:7842".into()),
    )
    .await?;
    eprintln!("CtrlStep listening on {}", listener.local_addr()?);
    axum::serve(listener, app).await?;
    Ok(())
}
