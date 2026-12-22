//! Per-invocation readiness and admission. No callbacks or I/O across this boundary.
use super::CtrlStepError;
use ctrlstep::Workflow;
use ctrlstep_graph::Frontier;
use pyo3::prelude::*;
use std::collections::VecDeque;

#[pyclass(module = "ctrlstep._native")]
pub struct LocalRun {
    frontier: Frontier<'static>,
    ready: VecDeque<usize>,
    running: Vec<bool>,
    width: usize,
}

#[pymethods]
impl LocalRun {
    #[new]
    fn new(plan: &str, width: usize) -> PyResult<Self> {
        let workflow: Workflow =
            serde_json::from_str(plan).map_err(|_| CtrlStepError::new_err("invalid workflow"))?;
        let graph = workflow.compile().map_err(CtrlStepError::new_err)?;
        if width == 0
            || workflow.delay_seconds != 0
            || workflow
                .tasks
                .iter()
                .any(|t| t.max_attempts != 1 || t.retry_seconds != 0)
        {
            return Err(CtrlStepError::new_err(
                "local runs require positive capacity, max_attempts=1 and no delays",
            ));
        }
        let frontier = graph.into_frontier();
        Ok(Self {
            ready: frontier.ready().into(),
            frontier,
            running: vec![false; workflow.tasks.len()],
            width,
        })
    }

    fn advance(&mut self, mut accepted: Vec<usize>) -> PyResult<Vec<usize>> {
        // Check the whole batch before releasing a single successor.
        accepted.sort_unstable();
        if accepted.windows(2).any(|pair| pair[0] == pair[1])
            || accepted.iter().any(|&i| self.running.get(i) != Some(&true))
        {
            return Err(CtrlStepError::new_err("invalid activity completion"));
        }
        for i in accepted {
            self.running[i] = false;
            self.ready.extend(
                self.frontier
                    .succeed(i)
                    .map_err(|_| CtrlStepError::new_err("inconsistent readiness"))?,
            );
        }
        let live = self.running.iter().filter(|&&r| r).count();
        let next: Vec<_> = self
            .ready
            .drain(..(self.width - live).min(self.ready.len()))
            .collect();
        for &i in &next {
            self.running[i] = true;
        }
        Ok(next)
    }
}
