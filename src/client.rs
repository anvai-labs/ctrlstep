use crate::{Lease, LeaseId, Resolution, Workflow};
use reqwest::{Method, StatusCode};
use serde::{Serialize, de::DeserializeOwned};
use serde_json::{Value, json};
use std::time::Duration;
use uuid::Uuid;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error(transparent)]
    Transport(#[from] reqwest::Error),
    #[error("CtrlStep returned {0}: {1}")]
    Response(StatusCode, String),
}

#[derive(Clone)]
pub struct Client {
    http: reqwest::Client,
    base: String,
    token: String,
}

impl Client {
    pub fn new(base: &str, token: String) -> Result<Self, Error> {
        Ok(Self {
            http: reqwest::Client::builder()
                .timeout(Duration::from_secs(15))
                .redirect(reqwest::redirect::Policy::none())
                .build()?,
            base: base.trim_end_matches('/').to_string(),
            token,
        })
    }

    async fn send<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&impl Serialize>,
    ) -> Result<T, Error> {
        let mut req = self
            .http
            .request(method, format!("{}/v1/{}", self.base, path))
            .bearer_auth(&self.token);
        if let Some(v) = body {
            req = req.json(v);
        }
        let response = req.send().await?;
        let status = response.status();
        if !status.is_success() {
            return Err(Error::Response(status, response.text().await?));
        }
        Ok(response.json().await?)
    }
    pub async fn submit(&self, graph: &Workflow) -> Result<Uuid, Error> {
        #[derive(serde::Deserialize)]
        struct Run {
            id: Uuid,
        }
        Ok(self
            .send::<Run>(Method::POST, "runs", Some(graph))
            .await?
            .id)
    }
    pub async fn run(&self, id: Uuid) -> Result<Value, Error> {
        self.send(Method::GET, &format!("runs/{id}"), None::<&()>)
            .await
    }
    pub async fn runs(&self) -> Result<Value, Error> {
        self.send(Method::GET, "runs", None::<&()>).await
    }
    pub async fn usage(&self) -> Result<Value, Error> {
        self.send(Method::GET, "usage", None::<&()>).await
    }
    pub async fn cancel(&self, id: Uuid) -> Result<Value, Error> {
        self.send(Method::POST, &format!("runs/{id}/cancel"), Some(&json!({})))
            .await
    }
    pub async fn register(&self, spec: &crate::Schedule) -> Result<Uuid, Error> {
        #[derive(serde::Deserialize)]
        struct Registered {
            id: Uuid,
        }
        Ok(self
            .send::<Registered>(Method::POST, "schedules", Some(spec))
            .await?
            .id)
    }
    pub async fn schedules(&self) -> Result<Value, Error> {
        self.send(Method::GET, "schedules", None::<&()>).await
    }
    pub async fn set_paused(&self, id: Uuid, paused: bool) -> Result<Value, Error> {
        let operation = if paused { "pause" } else { "resume" };
        self.send(
            Method::POST,
            &format!("schedules/{id}/{operation}"),
            Some(&json!({})),
        )
        .await
    }
    pub async fn claim(&self, activity: &str) -> Result<Option<Lease>, Error> {
        self.send(Method::POST, "claim", Some(&json!({"activity":activity})))
            .await
    }
    pub async fn renew(&self, lease: &LeaseId) -> Result<Value, Error> {
        self.send(Method::POST, "renew", Some(lease)).await
    }
    pub async fn resolve(&self, resolution: &Resolution) -> Result<Value, Error> {
        self.send(Method::POST, "resolve", Some(resolution)).await
    }
}
