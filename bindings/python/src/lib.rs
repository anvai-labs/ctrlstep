//! Keep credentials and lease IDs inside the Rust client boundary.
mod embedded;
mod primitives;

use ctrlstep::{Client, LeaseId, Outcome, Workflow, client::Error};
use pyo3::{create_exception, exceptions::PyRuntimeError, prelude::*};
use pyo3_async_runtimes::tokio::future_into_py;
use serde_json::Value;
use uuid::Uuid;

create_exception!(ctrlstep, CtrlStepError, PyRuntimeError);

// Never surface a URL, a request body or an untrusted error page to Python.
fn service_error(error: Error) -> PyErr {
    match error {
        Error::Response(status, _) => {
            CtrlStepError::new_err(format!("CtrlStep returned HTTP {}", status.as_u16()))
        }
        Error::Transport(_) => CtrlStepError::new_err("CtrlStep transport error"),
    }
}

fn run_id(value: &str) -> PyResult<Uuid> {
    value
        .parse()
        .map_err(|_| CtrlStepError::new_err("invalid run ID"))
}

#[pyclass(frozen, module = "ctrlstep")]
struct Lease {
    id: LeaseId,
    #[pyo3(get)]
    activity: String,
    #[pyo3(get)]
    attempt: i32,
    #[pyo3(get)]
    input: Py<PyAny>,
    #[pyo3(get)]
    parents: Py<PyAny>,
}

#[pymethods]
impl Lease {
    #[getter]
    fn run_id(&self) -> String {
        self.id.run_id.to_string()
    }

    #[getter]
    fn task(&self) -> &str {
        &self.id.task
    }
}

fn response(result: Result<Value, Error>) -> PyResult<String> {
    Ok(result.map_err(service_error)?.to_string())
}

#[pyclass(frozen)]
struct NativeClient(Client);

#[pymethods]
impl NativeClient {
    #[new]
    fn new(base: &str, token: String) -> PyResult<Self> {
        Ok(Self(Client::new(base, token).map_err(service_error)?))
    }

    fn submit<'py>(&self, py: Python<'py>, workflow: &str) -> PyResult<Bound<'py, PyAny>> {
        let workflow: Workflow = serde_json::from_str(workflow)
            .map_err(|_| CtrlStepError::new_err("invalid workflow"))?;
        workflow.validate().map_err(CtrlStepError::new_err)?;
        let client = self.0.clone();
        future_into_py(py, async move {
            Ok(client
                .submit(&workflow)
                .await
                .map_err(service_error)?
                .to_string())
        })
    }

    fn run<'py>(&self, py: Python<'py>, id: &str) -> PyResult<Bound<'py, PyAny>> {
        let id = run_id(id)?;
        let client = self.0.clone();
        future_into_py(py, async move { response(client.run(id).await) })
    }

    fn cancel<'py>(&self, py: Python<'py>, id: &str) -> PyResult<Bound<'py, PyAny>> {
        let id = run_id(id)?;
        let client = self.0.clone();
        future_into_py(py, async move { response(client.cancel(id).await) })
    }

    fn claim<'py>(&self, py: Python<'py>, activity: String) -> PyResult<Bound<'py, PyAny>> {
        let client = self.0.clone();
        future_into_py(py, async move {
            let Some(lease) = client.claim(&activity).await.map_err(service_error)? else {
                return Ok(None);
            };
            Python::attach(|py| {
                let loads = py.import("json")?.getattr("loads")?;
                Ok(Some(Lease {
                    id: lease.id,
                    activity,
                    attempt: lease.attempt,
                    input: loads.call1((lease.input.to_string(),))?.unbind(),
                    parents: loads
                        .call1((serde_json::json!(lease.parents).to_string(),))?
                        .unbind(),
                }))
            })
        })
    }

    fn renew<'py>(&self, py: Python<'py>, lease: &Lease) -> PyResult<Bound<'py, PyAny>> {
        let id = lease.id.clone();
        let client = self.0.clone();
        future_into_py(py, async move { response(client.renew(&id).await) })
    }

    #[pyo3(signature=(lease, output, error))]
    fn resolve<'py>(
        &self,
        py: Python<'py>,
        lease: &Lease,
        output: &str,
        error: Option<String>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let outcome = match error {
            Some(error) => Outcome::Failure { error },
            None => Outcome::Success {
                output: serde_json::from_str(output)
                    .map_err(|_| CtrlStepError::new_err("invalid output"))?,
            },
        };
        let resolution = lease.id.clone().resolve(outcome);
        let client = self.0.clone();
        future_into_py(
            py,
            async move { response(client.resolve(&resolution).await) },
        )
    }
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    primitives::register(module)?;
    module.add_class::<embedded::LocalRun>()?;
    module.add_class::<NativeClient>()?;
    module.add_class::<Lease>()?;
    module.add("CtrlStepError", module.py().get_type::<CtrlStepError>())
}
