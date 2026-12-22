//! Translate the Rust graph and ownership contracts without an executor.
use super::CtrlStepError;
use ctrlstep_graph::{Graph, TryClaim};
use pyo3::{create_exception, exceptions::PyValueError, prelude::*};

create_exception!(ctrlstep, Busy, CtrlStepError);
create_exception!(ctrlstep, Cancelled, CtrlStepError);

/// One in-memory completion graph. Indices follow input order.
#[pyclass(module = "ctrlstep")]
struct Frontier(ctrlstep_graph::Frontier<'static>);

#[pymethods]
impl Frontier {
    #[new]
    fn new(py: Python<'_>, tasks: Vec<(String, Vec<String>)>) -> PyResult<Self> {
        py.detach(move || Graph::compile(&tasks).map(|g| Self(g.into_frontier())))
            .map_err(|e| CtrlStepError::new_err(e.to_string()))
    }

    /// Includes previously issued tasks until their result is accepted.
    fn ready(&self) -> Vec<usize> {
        self.0.ready()
    }

    /// Accept a completed node and return newly eligible indices.
    fn succeed(&mut self, node: usize) -> PyResult<Vec<usize>> {
        self.0
            .succeed(node)
            .map_err(|e| CtrlStepError::new_err(e.to_string()))
    }
}

/// Exclusive half-open assignment. Abandon explicitly if work fails.
#[pyclass(module = "ctrlstep")]
struct Claim(Option<ctrlstep_graph::Claim>);

fn finished() -> PyErr {
    CtrlStepError::new_err("claim already released")
}

#[pymethods]
impl Claim {
    #[getter]
    fn start(&self) -> PyResult<usize> {
        Ok(self.0.as_ref().ok_or_else(finished)?.range().start)
    }
    #[getter]
    fn stop(&self) -> PyResult<usize> {
        Ok(self.0.as_ref().ok_or_else(finished)?.range().end)
    }
    /// Accept the complete assignment once.
    fn finish(&mut self) -> PyResult<()> {
        self.0
            .take()
            .ok_or_else(finished)?
            .finish()
            .map_err(|e| Cancelled::new_err(e.to_string()))
    }
    /// Drop an unfinished assignment and cancel its attempt.
    fn abandon(&mut self) -> PyResult<()> {
        drop(self.0.take().ok_or_else(finished)?);
        Ok(())
    }
}

/// Finite work shared by callers in this process. No threads are created.
#[pyclass(frozen, module = "ctrlstep")]
struct Morsels(ctrlstep_graph::Morsels);

#[pymethods]
impl Morsels {
    #[new]
    #[pyo3(signature = (length, *, grain, width))]
    fn new(length: usize, grain: usize, width: usize) -> PyResult<Self> {
        ctrlstep_graph::Morsels::new(length, grain, width)
            .map(Self)
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }
    /// Return None only after successful drain. Busy and Cancelled are distinct.
    fn try_claim(&self) -> PyResult<Option<Claim>> {
        match self.0.try_claim() {
            TryClaim::Work(c) => Ok(Some(Claim(Some(c)))),
            TryClaim::Busy => Err(Busy::new_err("outstanding work")),
            TryClaim::Cancelled => Err(Cancelled::new_err("attempt cancelled")),
            TryClaim::Drained => Ok(None),
        }
    }
    fn cancel(&self) {
        self.0.cancel();
    }
}

pub fn register(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Frontier>()?;
    module.add_class::<Claim>()?;
    module.add_class::<Morsels>()?;
    module.add("Busy", module.py().get_type::<Busy>())?;
    module.add("Cancelled", module.py().get_type::<Cancelled>())
}
